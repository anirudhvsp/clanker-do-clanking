import os
import re
import json
import time
import glob
import argparse
import subprocess
import requests
from dotenv import load_dotenv

load_dotenv()

class AgentListener:
    def __init__(self, target_dir, poll_interval=60):
        self.target_dir = os.path.abspath(target_dir)
        self.poll_interval = poll_interval
        self.state_file = os.path.join(self.target_dir, ".agent_state.json")
        self.token = os.getenv("GITHUB_TOKEN")
        
        if not self.token:
            raise ValueError("GITHUB_TOKEN environment variable is not set in .env")

        self.headers = {
            "Authorization": f"token {self.token}",
            "Accept": "application/vnd.github.v3+json"
        }

        print("Authenticating token with GitHub...")
        try:
            user_res = requests.get("https://api.github.com/user", headers=self.headers)
            user_res.raise_for_status()
            self.username = user_res.json()["login"]
            print(f"Successfully authenticated as: {self.username}")
        except Exception as e:
            raise RuntimeError(f"Failed to authenticate GitHub token. Is it valid? Error: {e}")

        print(f"\nInitializing agent for directory: {self.target_dir}")
        self.owner, self.repo = self._get_repo_info()
        print(f"Detected GitHub Repository: {self.owner}/{self.repo}")

        self.api_url = f"https://api.github.com/repos/{self.owner}/{self.repo}"
        self.auth_git_url = f"https://{self.username}:{self.token}@github.com/{self.owner}/{self.repo}.git"
        
        # Load local state to remember past conversations
        self.processed_issues = self._load_state()

    def _load_state(self):
        """Loads the persistent state from a local JSON file."""
        if os.path.exists(self.state_file):
            try:
                with open(self.state_file, "r") as f:
                    return json.load(f)
            except Exception as e:
                print(f"Warning: Could not read {self.state_file}. Starting fresh. Error: {e}")
        return {}

    def _save_state(self):
        """Saves the current state to a local JSON file."""
        try:
            with open(self.state_file, "w") as f:
                json.dump(self.processed_issues, f, indent=4)
        except Exception as e:
            print(f"Error saving state to {self.state_file}: {e}")

    def _get_repo_info(self):
        try:
            result = subprocess.run(
                ["git", "config", "--get", "remote.origin.url"],
                cwd=self.target_dir,
                capture_output=True,
                text=True,
                check=True
            )
            remote_url = result.stdout.strip()
            match = re.search(r"github\.com[:/](.+)/(.+?)(?:\.git)?$", remote_url)
            if match:
                return match.group(1), match.group(2)
            else:
                raise ValueError(f"Could not parse GitHub URL from: {remote_url}")
        except subprocess.CalledProcessError:
            raise RuntimeError(f"Failed to get git remote. Is '{self.target_dir}' a git repository?")

    def _get_latest_conversation_id(self):
        """Finds the most recently modified file in the agy brain directory."""
        brain_dir = os.path.expanduser("~/.gemini/antigravity-cli/brain/")
        if not os.path.isdir(brain_dir):
            return None
            
        files = glob.glob(os.path.join(brain_dir, "*"))
        if not files:
            return None
            
        # Sort by modification time and grab the newest
        latest_file = max(files, key=os.path.getmtime)
        return os.path.basename(latest_file)

    def poll_issues(self):
        print(f"[{self.repo}] Polling for new open issues...")
        try:
            response = requests.get(
                f"{self.api_url}/issues", 
                headers=self.headers, 
                params={"state": "open", "labels": "agent-task"}
            )
            response.raise_for_status()
            issues = response.json()

            for issue in issues:
                if "pull_request" in issue:
                    continue
                
                # Use string for JSON keys
                issue_number_str = str(issue["number"])
                
                comments_res = requests.get(issue["comments_url"], headers=self.headers)
                comments_res.raise_for_status()
                comments = comments_res.json()
                
                human_comments = [c for c in comments if c["user"]["login"] != self.username]
                
                is_modification = False
                latest_human_comment = None
                trigger_id = "original_body" 

                if human_comments:
                    latest_human_comment = human_comments[-1]
                    trigger_id = str(latest_human_comment["id"])

                # Retrieve saved state for this issue
                saved_state = self.processed_issues.get(issue_number_str, {})
                saved_trigger_id = saved_state.get("trigger_id")
                saved_conv_id = saved_state.get("conv_id")

                needs_processing = False
                if not saved_state:
                    needs_processing = True
                elif saved_trigger_id != trigger_id:
                    needs_processing = True
                    is_modification = True

                if needs_processing:
                    tag = "Modification" if is_modification else "New"
                    print(f"\n[+] [{tag}] Issue detected in {self.repo}: #{issue['number']} - {issue['title']}")
                    
                    success, new_conv_id = self.process_issue(issue, is_modification, latest_human_comment, saved_conv_id)
                    
                    if success:
                        self.processed_issues[issue_number_str] = {
                            "trigger_id": trigger_id,
                            "conv_id": new_conv_id or saved_conv_id
                        }
                        self._save_state()

        except Exception as e:
            print(f"Error polling issues for {self.repo}: {e}")

    def process_issue(self, issue, is_modification, latest_comment, saved_conv_id):
        issue_number = issue["number"]
        title = issue["title"]
        body = issue.get("body", "") or ""
        
        branch_name = f"agent-dev/issue-{issue_number}"
        base_branch = "master"

        try:
            print(f"Syncing repository and preparing branch: {branch_name}...")
            
            subprocess.run(["git", "checkout", base_branch], cwd=self.target_dir, check=True, capture_output=True)
            subprocess.run(["git", "pull", self.auth_git_url, base_branch], cwd=self.target_dir, check=True, capture_output=True)

            if is_modification:
                subprocess.run(["git", "fetch", self.auth_git_url], cwd=self.target_dir, check=True, capture_output=True)
                subprocess.run(["git", "checkout", branch_name], cwd=self.target_dir, check=True, capture_output=True)
                subprocess.run(["git", "pull", self.auth_git_url, branch_name], cwd=self.target_dir, capture_output=True)
                
                if saved_conv_id:
                    print(f"Resuming conversation ID: {saved_conv_id}")
                    # Use --conversation flag to resume context
                    agent_command = [
                        "agy", 
                        "--conversation", saved_conv_id, 
                        "--prompt", f"New Feedback/Modification: {latest_comment['body']}\n\nIMPORTANT: When finished, output your summary starting exactly with ### FINAL SUMMARY ###"
                    ]
                else:
                    # Fallback if we somehow lost the ID
                    system_prompt = (
                        f"You are working on an existing feature branch.\n"
                        f"Original: {title}\n{body}\n"
                        f"New Feedback: {latest_comment['body']}\n\n"
                        f"IMPORTANT: Output your summary starting exactly with ### FINAL SUMMARY ###"
                    )
                    agent_command = ["agy", "--prompt", system_prompt]

            else:
                subprocess.run(["git", "checkout", "-B", branch_name], cwd=self.target_dir, check=True, capture_output=True)
                
                system_prompt = (
                    f"You are an expert developer. Fulfill the following requirement:\n"
                    f"Title: {title}\nDescription: {body}\n\n"
                    f"IMPORTANT: When you have finished your work, you MUST provide a high-level summary of the files changed. "
                    f"You must begin this final summary block exactly with the text: ### FINAL SUMMARY ###"
                )
                agent_command = ["agy", "--dangerously-skip-permissions", "--prompt", system_prompt]

            print("Spawning AGY agent...")
            
            process = subprocess.Popen(
                agent_command,
                cwd=self.target_dir,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1
            )
            
            agent_output_lines = []
            for line in iter(process.stdout.readline, ''):
                print(line, end="")
                agent_output_lines.append(line)
                
            process.stdout.close()
            return_code = process.wait()
            
            if return_code != 0:
                raise RuntimeError(f"AGY agent exited with code {return_code}")
                
            full_agent_output = "".join(agent_output_lines)
            print("Agent execution finished.")

            # --- Extract the Conversation ID using your filesystem hack ---
            captured_conv_id = self._get_latest_conversation_id()
            if captured_conv_id:
                print(f"[SYSTEM] Linked to Conversation ID: {captured_conv_id}")

            print("Checking for modifications...")
            subprocess.run(["git", "add", "."], cwd=self.target_dir, check=True)
            
            status = subprocess.run(["git", "status", "--porcelain"], cwd=self.target_dir, capture_output=True, text=True)
            if not status.stdout.strip():
                print("Agent did not make any file changes. Aborting PR update.")
                subprocess.run(["git", "checkout", base_branch], cwd=self.target_dir, check=True, capture_output=True)
                return True, captured_conv_id

            commit_prefix = "Update" if is_modification else "Agent implementation"
            commit_msg = f"{commit_prefix} for issue #{issue_number}: {title}"
            subprocess.run(["git", "commit", "-m", commit_msg], cwd=self.target_dir, check=True, capture_output=True)
            
            print("Pushing code to remote...")
            subprocess.run(["git", "push", "--force", "-u", self.auth_git_url, branch_name], cwd=self.target_dir, check=True, capture_output=True)

            parsed_summary = "*(No summary provided by agent)*"
            if "### FINAL SUMMARY ###" in full_agent_output:
                parsed_summary = full_agent_output.split("### FINAL SUMMARY ###")[-1].strip()

            pr_check_res = requests.get(
                f"{self.api_url}/pulls",
                headers=self.headers,
                params={"head": f"{self.owner}:{branch_name}", "state": "open"}
            )
            existing_prs = pr_check_res.json()

            if not existing_prs:
                print("Creating new Pull Request...")
                pr_body = (
                    f"Automated PR generated by AGY Agent.\n\n"
                    f"Resolves #{issue_number}\n\n"
                    f"### Agent Strategy & Summary\n{parsed_summary}\n\n"
                    f"---\n"
                    f"<details><summary><b>Full Execution Log</b></summary>\n\n"
                    f"```text\n{full_agent_output}\n```\n"
                    f"</details>"
                )
                pr_payload = {
                    "title": f"Resolve #{issue_number}: {title}",
                    "head": branch_name,
                    "base": base_branch,
                    "body": pr_body
                }
                pr_res = requests.post(f"{self.api_url}/pulls", headers=self.headers, json=pr_payload)
                pr_res.raise_for_status()
                pr_html_url = pr_res.json()["html_url"]
            else:
                pr_html_url = existing_prs[0]["html_url"]
                print(f"PR already exists. Updated existing PR: {pr_html_url}")

            print("Linking execution log to Issue...")
            comment_prefix = "Modifications applied successfully" if is_modification else "The AGY agent has completed development"
            comment_body = (
                f"{comment_prefix}.\n"
                f"Review the implementation: {pr_html_url}\n\n"
                f"### Agent Strategy & Summary\n{parsed_summary}\n\n"
                f"---\n"
                f"<details><summary><b>Full Execution Log</b></summary>\n\n"
                f"```text\n{full_agent_output}\n```\n"
                f"</details>"
            )
            requests.post(f"{self.api_url}/issues/{issue_number}/comments", headers=self.headers, json={"body": comment_body}).raise_for_status()

            print(f"--- Workflow Complete. PR: {pr_html_url} ---")
            return True, captured_conv_id

        except Exception as e:
            print(f"[-] Workflow failed: {e}")
            try:
                error_payload = {"body": f"**Agent Execution Failed:**\n```\n{str(e)}\n```"}
                requests.post(f"{self.api_url}/issues/{issue_number}/comments", headers=self.headers, json=error_payload)
            except:
                pass
            return False, None
            
        finally:
            try:
                subprocess.run(["git", "checkout", base_branch], cwd=self.target_dir, capture_output=True)
            except:
                pass

    def run_loop(self):
        try:
            while True:
                self.poll_issues()
                time.sleep(self.poll_interval)
        except KeyboardInterrupt:
            print(f"\nStopping listener for {self.target_dir}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run AGY Agent Listener for a specific repository directory.")
    parser.add_argument("directory", help="The absolute or relative path to the local git repository.")
    parser.add_argument("--interval", type=int, default=60, help="Polling interval in seconds.")
    
    args = parser.parse_args()

    if not os.path.isdir(args.directory):
        print(f"Error: Directory '{args.directory}' does not exist.")
        exit(1)

    listener = AgentListener(target_dir=args.directory, poll_interval=args.interval)
    listener.run_loop()
