import os
import shutil
import tempfile
from pathlib import Path
import pytest
from agent_task.core import TaskStore, Task

@pytest.fixture
def temp_workspace():
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)

def test_create_and_lifecycle(temp_workspace):
    store = TaskStore(temp_workspace)
    
    # 1. Create task without dependencies -> should be 'todo'
    task1 = store.create_task("Test task 1", description="Hello world")
    assert task1.status == "todo"
    assert (temp_workspace / "tasks" / "todo" / f"{task1.id}.json").is_file()
    
    # 2. Create task with dependencies -> should be 'pending'
    task2 = store.create_task("Test task 2", dependencies=[task1.id])
    assert task2.status == "pending"
    assert (temp_workspace / "tasks" / "pending" / f"{task2.id}.json").is_file()
    
    # 3. Claim task 1
    claimed = store.claim_task(task1.id, assignee="agent_alice")
    assert claimed is not None
    assert claimed.assignee == "agent_alice"
    assert claimed.status == "in_progress"
    assert not (temp_workspace / "tasks" / "todo" / f"{task1.id}.json").is_file()
    assert (temp_workspace / "tasks" / "in_progress" / f"{task1.id}.agent_alice.json").is_file()
    
    # Try to claim again -> should fail (optimistic lock)
    double_claim = store.claim_task(task1.id, assignee="agent_bob")
    assert double_claim is None
    
    # 4. Complete task 1 -> should promote task 2 to 'todo'
    completed = store.complete_task(task1.id, "agent_alice")
    assert completed is not None
    assert completed.status == "done"
    assert (temp_workspace / "tasks" / "done" / f"{task1.id}.json").is_file()
    assert not (temp_workspace / "tasks" / "in_progress" / f"{task1.id}.agent_alice.json").is_file()
    
    # Task 2 dependency resolved! Should be in todo/
    assert not (temp_workspace / "tasks" / "pending" / f"{task2.id}.json").is_file()
    assert (temp_workspace / "tasks" / "todo" / f"{task2.id}.json").is_file()
    
    # List tasks
    tasks = store.list_tasks()
    assert len(tasks) == 2
