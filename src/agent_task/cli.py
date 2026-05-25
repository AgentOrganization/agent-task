import sys
import argparse
from pathlib import Path
from .core import TaskStore

def main():
    parser = argparse.ArgumentParser(description="Decentralized file-backed task board for AI agents.")
    parser.add_argument("-w", "--workspace", default=".", help="Path to the agent-drive workspace. Defaults to '.'")
    
    subparsers = parser.add_subparsers(dest="command", required=True)
    
    # Create command
    create_parser = subparsers.add_parser("create", help="Create a new task")
    create_parser.add_argument("title", help="Task title")
    create_parser.add_argument("-d", "--desc", default="", help="Task description")
    create_parser.add_argument("--dep", nargs="*", default=[], help="Dependencies (task IDs)")
    create_parser.add_argument("--input", help="Input URI (e.g. agentdrive://...)")
    create_parser.add_argument("--output", help="Output URI (e.g. agentdrive://...)")
    
    # Claim command
    claim_parser = subparsers.add_parser("claim", help="Claim a task from todo")
    claim_parser.add_argument("task_id", help="ID of the task to claim")
    claim_parser.add_argument("assignee", help="Identity of the claiming agent")
    
    # Complete command
    complete_parser = subparsers.add_parser("complete", help="Complete an in-progress task")
    complete_parser.add_argument("task_id", help="ID of the task to complete")
    complete_parser.add_argument("assignee", help="Identity of the claiming agent")
    complete_parser.add_argument("--output", help="Optional output URI")
    
    # List command
    list_parser = subparsers.add_parser("ls", help="List tasks")
    list_parser.add_argument("--status", choices=["pending", "todo", "in_progress", "done", "archived"], help="Filter by status")

    args = parser.parse_args()
    
    store = TaskStore(args.workspace)
    
    if args.command == "create":
        task = store.create_task(
            title=args.title,
            description=args.desc,
            dependencies=args.dep,
            input_uri=args.input,
            output_uri=args.output
        )
        print(f"Task created: {task.id} (status: {task.status})")
        
    elif args.command == "claim":
        task = store.claim_task(args.task_id, args.assignee)
        if task:
            print(f"Task {task.id} successfully claimed by {args.assignee}!")
        else:
            print(f"Error: Could not claim task {args.task_id}. It may be already claimed or missing.")
            sys.exit(1)
            
    elif args.command == "complete":
        task = store.complete_task(args.task_id, args.assignee, output_uri=args.output)
        if task:
            print(f"Task {task.id} marked as completed!")
        else:
            print(f"Error: Could not find task {args.task_id} assigned to {args.assignee} in progress.")
            sys.exit(1)
            
    elif args.command == "ls":
        tasks = store.list_tasks(state=args.status)
        if not tasks:
            print("No tasks found.")
            return
            
        print(f"{'ID':<28} | {'Title':<30} | {'Status':<12} | {'Assignee':<15}")
        print("-" * 95)
        for t in tasks:
            assignee = t.assignee or "-"
            print(f"{t.id:<28} | {t.title[:30]:<30} | {t.status:<12} | {assignee:<15}")

if __name__ == "__main__":
    main()
