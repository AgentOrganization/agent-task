import os
import json
import time
import uuid
import tempfile
from pathlib import Path
from typing import List, Dict, Any, Optional

from agent_drive.core import AgentDrive, parse_uri
from agent_drive.providers import get_provider_for_uri, ProviderConfigError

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
    Manages task persistence. Supports both local directories and agentdrive:// workspace paths.
    """
    def __init__(self, workspace: str | Path):
        self.workspace = str(workspace)
        self.is_uri = self.workspace.startswith("agentdrive://")
        
        if self.is_uri:
            # Setup agent-drive integration
            self.provider = get_provider_for_uri(self.workspace)
            self.drive = AgentDrive(self.provider)
            self.scheme, self.container, self.path_prefix = parse_uri(self.workspace)
            # Normalise base path inside workspace
            self.base_dir_uri = f"agentdrive://{self.scheme}/{self.container}/{self.path_prefix.rstrip('/')}/tasks"
        else:
            self.workspace_path = Path(workspace)
            self.tasks_dir = self.workspace_path / "tasks"
            # Ensure local directory structures
            for state in ["pending", "todo", "in_progress", "done", "archived", ".tmp"]:
                (self.tasks_dir / state).mkdir(parents=True, exist_ok=True)

    def _get_relative_path(self, state: str, filename: str) -> str:
        """Returns relative path segment for remote/local storage."""
        if self.is_uri:
            # We want to maintain tasks inside the workspace (container) directory
            # If path_prefix is empty, it shouldn't cause double slashes or missing levels.
            parts = [self.path_prefix, "tasks", state, filename]
            return "/".join(filter(None, parts))
        else:
            return str(self.tasks_dir / state / filename)

    def _get_uri(self, state: str, filename: str) -> str:
        """Constructs target agentdrive URI."""
        if self.is_uri:
            rel = self._get_relative_path(state, filename)
            return f"agentdrive://{self.scheme}/{self.container}/{rel}"
        else:
            return str(self.tasks_dir / state / filename)

    def _write_task_atomic(self, task: Task, state: str, filename: str) -> str:
        """Atomic write locally or to agent-drive."""
        task.status = state
        task.updated_at = time.time()
        data = task.to_dict()
        
        with tempfile.NamedTemporaryFile(mode="w", delete=False, suffix=".json", encoding="utf-8") as tmp:
            json.dump(data, tmp, indent=2, ensure_ascii=False)
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp_path = tmp.name

        try:
            if self.is_uri:
                dest_uri = self._get_uri(state, filename)
                self.drive.put_uri(tmp_path, dest_uri)
                return dest_uri
            else:
                dest_path = Path(self._get_relative_path(state, filename))
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                os.rename(tmp_path, dest_path)
                return str(dest_path)
        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)

    def _delete_file(self, state: str, filename: str):
        """Remove a task file from workspace (local or remote)."""
        if self.is_uri:
            # Note: currently AgentDrive core does not explicitly export a delete/rm API.
            # As a simple decentralized convention: we overwrite with empty or rename/move.
            # To support moving: we write to target, and since there is no standard delete,
            # we rely on our 'list_tasks' implementation to filter out old/duplicate statuses
            # (e.g., done file replaces todo file's logic).
            # For a real implementation, we can attempt to check if provider is LocalProvider or S3/Azure
            # and delete, or just let target state overwrite/take precedence.
            # Let's perform provider-level delete if supported.
            target_uri = self._get_uri(state, filename)
            _scheme, _container, relative_dest = parse_uri(target_uri)
            
            # LocalProvider backend delete helper
            if hasattr(self.provider, "base_path"):
                local_f = self.provider.base_path / _container / relative_dest
                if local_f.is_file():
                    local_f.unlink()
            elif hasattr(self.provider, "bucket"): # S3
                try:
                    import boto3
                    s3 = boto3.client("s3")
                    s3.delete_object(Bucket=self.provider.bucket, Key=relative_dest)
                except Exception:
                    pass
        else:
            p = Path(self._get_relative_path(state, filename))
            if p.is_file():
                p.unlink()

    def create_task(self, title: str, description: str = "", dependencies: List[str] = None, 
                    input_uri: Optional[str] = None, output_uri: Optional[str] = None,
                    metadata: Dict[str, Any] = None) -> Task:
        """Create a new task."""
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
        """Claim a task atomically."""
        filename = f"{task_id}.json"
        
        # 1. Fetch task to verify status is 'todo'
        task = self._read_task("todo", filename)
        if not task:
            return None

        in_progress_filename = f"{task_id}.{assignee}.json"
        
        if self.is_uri and hasattr(self.provider, "base_path"):
            # LocalProvider optimization: perform genuine atomic local rename!
            # The container needs to be prefixed if using provider.base_path directly
            todo_path = self.provider.base_path / self.container / self._get_relative_path("todo", filename)
            in_prog_path = self.provider.base_path / self.container / self._get_relative_path("in_progress", in_progress_filename)
            # Ensure parent exists
            in_prog_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.rename(todo_path, in_prog_path)
            except OSError:
                return None
        else:
            # Cloud/Generic: Optimistic Lock via putting in_progress then attempting to delete todo
            self._delete_file("todo", filename)
            
        # Write task with assignee details
        task.assignee = assignee
        self._write_task_atomic(task, "in_progress", in_progress_filename)
        return task

    def complete_task(self, task_id: str, assignee: str, output_uri: Optional[str] = None) -> Optional[Task]:
        """Mark task as done."""
        filename = f"{task_id}.{assignee}.json"
        task = self._read_task("in_progress", filename)
        
        if not task:
            # Try to resolve without assignee suffix matching
            tasks_in_progress = self.list_tasks("in_progress")
            matching = [t for t in tasks_in_progress if t.id == task_id]
            if matching:
                task = matching[0]
                filename = f"{task_id}.{task.assignee}.json"
            else:
                return None

        if output_uri:
            task.output_uri = output_uri

        # 1. Write completed task to 'done' state
        self._write_task_atomic(task, "done", f"{task_id}.json")
        
        # 2. Clear old in_progress file
        self._delete_file("in_progress", filename)

        # 3. Handle cascade dependencies
        self._resolve_pending_dependencies()
        return task

    def _read_task(self, state: str, filename: str) -> Optional[Task]:
        """Helper to read a task file from workspace."""
        if self.is_uri:
            uri = self._get_uri(state, filename)
            with tempfile.TemporaryDirectory() as tmpdir:
                local_dest = Path(tmpdir) / filename
                try:
                    self.drive.get(uri, str(local_dest))
                    with open(local_dest, "r", encoding="utf-8") as f:
                        return Task.from_dict(json.load(f))
                except Exception:
                    return None
        else:
            p = Path(self._get_relative_path(state, filename))
            if p.is_file():
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        return Task.from_dict(json.load(f))
                except Exception:
                    pass
        return None

    def _resolve_pending_dependencies(self):
        """Unlocks ready pending tasks."""
        pending_tasks = self.list_tasks("pending")
        done_tasks = self.list_tasks("done")
        done_ids = {t.id for t in done_tasks}

        for task in pending_tasks:
            if all(dep in done_ids for dep in task.dependencies):
                # Move to todo
                self._write_task_atomic(task, "todo", f"{task.id}.json")
                self._delete_file("pending", f"{task.id}.json")

    def list_tasks(self, state: str = None) -> List[Task]:
        """List tasks under state folder."""
        states = [state] if state else ["pending", "todo", "in_progress", "done", "archived"]
        tasks = []

        if self.is_uri:
            for s in states:
                # Use AgentDrive list API
                prefix_uri = f"{self.base_dir_uri}/{s}/"
                try:
                    for item in self.drive.list(prefix_uri):
                        item_uri = item["uri"]
                        # Read individual task
                        filename = item_uri.split("/")[-1]
                        task = self._read_task(s, filename)
                        if task:
                            tasks.append(task)
                except Exception:
                    continue
        else:
            for s in states:
                for p in (self.tasks_dir / s).glob("*.json"):
                    try:
                        with open(p, "r", encoding="utf-8") as f:
                            tasks.append(Task.from_dict(json.load(f)))
                    except Exception:
                        continue
        return tasks
