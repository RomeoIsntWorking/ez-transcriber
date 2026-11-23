import sys
from pathlib import Path
from core.core import PipelineCore
from core.task import TaskFactory, TaskType


def prompt_task_type() -> TaskType | None:
    print("\n--- Select Source Type ---")
    print("1. YouTube URL")
    print("2. Local Media File")
    print("3. Done / Start Processing")
    print("q. Quit")

    choice = input("Enter choice (1-3 or q): ").strip().lower()

    if choice == "1":
        return TaskType.YT_LINK
    elif choice == "2":
        return TaskType.LOCAL_FILE
    elif choice in ("3", ""):
        return None
    elif choice in ("q", "quit", "exit"):
        sys.exit(0)
    else:
        print("[!] Invalid selection. Please enter 1, 2, 3, or q.")
        return prompt_task_type()


def main():
    core = PipelineCore()
    print("=" * 50)
    print("      Immersion Subtitle & Audio Pipeline")
    print("=" * 50)

    while True:
        task_type = prompt_task_type()

        # User chose "Done / Start Processing"
        if task_type is None:
            if not core.queue:
                print("[!] Queue is currently empty. Add at least one task first.")
                continue
            
            # Run the batch
            core.process_task_list()

            # Ask if they want to run another batch
            again = input("Process another batch? (y/n): ").strip().lower()
            if again not in ("y", "yes"):
                print("Exiting.")
                break
            continue

        # Prompt for the path / URL
        prompt_label = "YouTube URL" if task_type == TaskType.YT_LINK else "Local file path"
        source_input = input(f"Enter {prompt_label}: ").strip()

        # Let TaskFactory validate input (checks URLs and file existence)
        try:
            task = TaskFactory.create(source=source_input, task_type=task_type)
            core.load_task(task)
        except (ValueError, FileNotFoundError) as err:
            print(f"[Error] {err}")


if __name__ == "__main__":
    main()