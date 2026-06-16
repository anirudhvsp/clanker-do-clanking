## Clanker Do Clanking

A lightweight, local automation service that bridges GitHub Issues and the AGY CLI. This script transforms any local Git repository into an autonomous development pipeline by polling for new issues, delegating the requirements to an AI agent, and automatically raising Pull Requests with the completed code.

## 🚀 Features

* **Zero-Touch Git Authentication:** Dynamically injects GitHub tokens into remote URLs to completely bypass interactive terminal prompts during `push` and `pull`.
* **Dynamic Repository Mapping:** Automatically detects the target repository's owner and name by parsing the local `git remote origin`, allowing one script to serve multiple projects seamlessly.
* **Continuous Feedback Loop:** Listens to new comments on existing issues. If an issue is updated, the agent checks out the active feature branch, reads the feedback, modifies the code, and force-pushes updates to the existing Pull Request.
* **Intelligent Context Resumption:** Utilizes a local `.agent_state.json` file alongside the AGY `brain` directory to track conversation IDs. Modification runs perfectly resume the agent's exact context window without hallucinating or cross-contaminating issues.
* **Live Execution Logs:** Streams the agent's thought process directly to your terminal while simultaneously parsing the final summary to embed inside the GitHub PR and Issue comments.

## 📋 Prerequisites

1. **Python 3.8+**
2. **AGY CLI** installed and accessible globally in your terminal.
3. A local target git repository that is linked to a remote GitHub repository.
4. A GitHub Personal Access Token (PAT) with `repo` (Classic) or Write access to Issues/Pull Requests (Fine-Grained).

## 🛠️ Installation

1. Clone or download this script to your local machine.
2. Install the required Python dependencies:
  ```
     pip install requests python-dotenv
  ```

3. Create a `.env` file in the same directory as the script and add your GitHub token:

    ```
        GITHUB_TOKEN=ghp_your_personal_access_token_here
    ```


## 💻 Usage

Run the script by passing the absolute or relative path to the local repository you want the agent to monitor.

Bash

```
python3 agent_listener.py /path/to/your/project
```

**Optional Arguments:**

- `--interval`: Time in seconds between polling GitHub for new issues (Default is `60`).
    

Bash

```
python3 agent_listener.py ../frontendV1.1 --interval 30
```

_Note: You can run multiple instances of this script in separate terminal tabs targeting different project directories simultaneously._

## 🔄 How the Workflow Operates

1. **Triggering the Agent:** Create a new Issue in your GitHub repository and add the label `agent-task`. The script ignores all issues without this label.
    
2. **Execution:** The script detects the issue, creates a new branch (`agent-dev/issue-[ID]`), and spawns the AGY agent using the issue title and description as the system prompt.
    
3. **Committing:** Once the agent finishes, the script stages all modified files, commits them, and pushes the branch to the remote repository.
    
4. **Pull Request:** A PR is automatically raised against the `master` branch. The agent's execution log and strategy summary are attached to both the PR description and a comment on the original issue.
    
5. **Revisions:** If you are unsatisfied with the PR, simply leave a comment on the original GitHub issue. The script will detect the new comment, resume the agent's memory, check out the branch, make the edits, and update the PR.
    

## 📂 State Management

The script creates a `.agent_state.json` file in the root of your target repository. This file tracks processed comment IDs and AGY conversation hashes.

**Do not delete this file** while an issue is actively being worked on, or the agent will lose its conversational memory for that specific issue on the next modification run. (It is recommended to add `.agent_state.json` to your global or project `.gitignore`).
