import os
import json
import time
import uuid
from pathlib import Path
from typing import List, Dict, Any, Optional

class Task:
    """
    Task definition matching agent-task core specification.
    """
    def __init__(
        self,
        id: str,
        title: str,
        description: str = "",
        status: str = "todo",  # pending, todo, in_progress, done, archived
        assignee: Optional[str] = None,
        dependencies: List[str] = None,
        input_uri: Optional[str] = None,
        output_uri: Optional[str] = None,
        created_at: float = None,
        updated_at: float = None,
        metadata: Dict[str, Any] = None,
    ):
        self.id = id or f"task_{int(time.time()*1000)}_{uuid.uuid4().hex[:6]}"
        self.title = title
        self.description = description
        self.status = status
        self.assignee = assignee
        self.dependencies = dependencies or []
        self.input_uri = input_uri
        self.output_uri = output_uri
        self.created_at = created_at or time.time()
        self.updated_at = updated_at or self.created_at
        self.metadata = metadata or {}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "status": self.status,
            "assignee": self.assignee,
            "dependencies": self.dependencies,
            "input_uri": self.input_uri,
            "output_uri": self.output_uri,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Task":
        return cls(
            id=data.get("id"),
            title=data.get("title", ""),
            description=data.get("description", ""),
            status=data.get("status", "todo"),
            assignee=data.get("assignee"),
            dependencies=data.get("dependencies", []),
            input_uri=data.get("input_uri"),
            output_uri=data.get("output_uri"),
            created_at=data.get("created_at"),
            updated_at=data.get("updated_at"),
            metadata=data.get("metadata", {}),
        )


class TaskStore:
    """
    Manages task persistence within a physical directory of agent-drive workspace.
    """
    def __init__(self, workspace_path: str | Path):
        self.workspace_path = Path(workspace_path)
        self.tasks_dir = self.workspace_path / "tasks"
        
        # Ensure directory structures
        for state in ["pending", "todo", "in_progress", "done", "archived", ".tmp"]:
            (self.tasks_dir / state).mkdir(parents=True, exist_ok=True)

    def _write_task_atomic(self, task: Task, state: str, filename: str) -> Path:
        """Atomic write via tempfile & rename on the same filesystem."""
        task.status = state
        task.updated_at = time.time()
        data = task.to_dict()
        
        tmp_dir = self.tasks_dir / ".tmp"
        dest_dir = self.tasks_dir / state
        dest_path = dest_dir / filename
        
        # Write to temp file
        temp_file = tmp_dir / f"{filename}.tmp"
        with open(temp_file, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
            
        os.rename(temp_file, dest_path)
        return dest_path

    def create_task(self, title: str, description: str = "", dependencies: List[str] = None, 
                    input_uri: Optional[str] = None, output_uri: Optional[str] = None,
                    metadata: Dict[str, Any] = None) -> Task:
        """Create a new task in pending or todo status depending on dependencies."""
        task_id = f"task_{int(time.time()*1000)}_{uuid.uuid4().hex[:6]}"
        status = "pending" if dependencies else "todo"
        
        task = Task(
            id=task_id,
            title=title,
            description=description,
            status=status,
            dependencies=dependencies,
            input_uri=input_uri,
            output_uri=output_uri,
            metadata=metadata
        )
        
        self._write_task_atomic(task, status, f"{task_id}.json")
        return task

    def claim_task(self, task_id: str, assignee: str) -> Optional[Task]:
        """
        Atomically claim a task from 'todo' into 'in_progress'.
        Uses os.rename to guarantee optimistic locking concurrency.
        """
        todo_path = self.tasks_dir / "todo" / f"{task_id}.json"
        if not todo_path.is_file():
            return None

        # Prepare new claimed structure
        in_progress_filename = f"{task_id}.{assignee}.json"
        in_progress_path = self.tasks_dir / "in_progress" / in_progress_filename

        try:
            # Atomic swap on POSIX file systems
            os.rename(todo_path, in_progress_path)
        except OSError:
            # Claim failed, task might already be claimed or missing
            return None

        # Load and update assignee metadata
        try:
            with open(in_progress_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            task = Task.from_dict(data)
            task.assignee = assignee
            
            # Rewrite metadata atomically in in_progress
            self._write_task_atomic(task, "in_progress", in_progress_filename)
            return task
        except Exception:
            return None

    def complete_task(self, task_id: str, assignee: str, output_uri: Optional[str] = None) -> Optional[Task]:
        """Complete a task, moving it to 'done', and evaluating blocked pending tasks."""
        filename = f"{task_id}.{assignee}.json"
        in_progress_path = self.tasks_dir / "in_progress" / filename
        
        # Fallback to look up task_id without matching assignee
        if not in_progress_path.is_file():
            candidates = list(self.tasks_dir.glob(f"in_progress/{task_id}.*.json"))
            if candidates:
                in_progress_path = candidates[0]
                filename = in_progress_path.name
            else:
                return None

        # Load task
        try:
            with open(in_progress_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            task = Task.from_dict(data)
        except Exception:
            return None

        if output_uri:
            task.output_uri = output_uri

        # Move atomically to 'done' (dropping assignee tag in filename)
        done_filename = f"{task_id}.json"
        done_path = self.tasks_dir / "done" / done_filename
        
        # Write updated content to done first via tmp
        self._write_task_atomic(task, "done", done_filename)
        
        # Delete from in_progress
        try:
            in_progress_path.unlink()
        except OSError:
            pass

        # Trigger DAG check to unlock blocked pending tasks
        self._resolve_pending_dependencies()
        
        return task

    def _resolve_pending_dependencies(self):
        """Scan all pending tasks and promote them to todo if all dependencies are 'done'."""
        pending_dir = self.tasks_dir / "pending"
        done_dir = self.tasks_dir / "done"
        
        done_ids = {p.stem for p in done_dir.glob("*.json")}
        
        for p in pending_dir.glob("*.json"):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)
                task = Task.from_dict(data)
                
                # Check if all dependencies are satisfied
                if all(dep in done_ids for dep in task.dependencies):
                    # Move to todo
                    todo_path = self.tasks_dir / "todo" / p.name
                    self._write_task_atomic(task, "todo", p.name)
                    p.unlink()
            except Exception:
                continue

    def list_tasks(self, state: str = None) -> List[Task]:
        """List tasks across all or a specific state."""
        states = [state] if state else ["pending", "todo", "in_progress", "done", "archived"]
        tasks = []
        
        for s in states:
            for p in (self.tasks_dir / s).glob("*.json"):
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    tasks.append(Task.from_dict(data))
                except Exception:
                    continue
        return tasks
