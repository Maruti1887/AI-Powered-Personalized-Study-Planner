import os
from crewai import Agent, Task, Crew, Process, LLM
from crewai.tools import tool
from duckduckgo_search import DDGS

# --- 1. CONFIG ---
# WARNING: I removed your key for safety. Paste it back inside the quotes below.
os.environ["GEMINI_API_KEY"] = "api key removed for safety"

my_llm = LLM(
    model="gemini/gemini-2.0-flash-lite",
    api_key=os.environ["GEMINI_API_KEY"]

    
)

# --- 2. CUSTOM SEARCH TOOL ---
@tool("web_search")
def perform_search(query: str):
    """Searches the web for the query and returns the top result."""
    try:
        # Changed to max_results=1 to save time and API limits
        results = DDGS().text(query, max_results=1)
        if results:
            return f"Title: {results[0]['title']}\nLink: {results[0]['href']}"
        return "No results found."
    except Exception as e:
        return f"Error searching: {e}"

# --- 3. AGENTS ---
manager_agent = Agent(
    role='Senior Engineering Manager',
    goal='Create a list of missing skills',
    backstory="You decide what topics a junior dev needs to learn.",
    llm=my_llm,
    allow_delegation=False, # Don't ask others for help
    max_iter=2              # Stop after 2 thoughts
)

teacher_agent = Agent(
    role='Technical Curriculum Creator',
    goal='Write a study plan with links',
    backstory="You find real YouTube and LeetCode links. If you cannot find a link, move on.",
    llm=my_llm,
    tools=[perform_search],
    allow_delegation=False, # Don't ask others for help
    max_iter=3,             # Stop after 3 thoughts (Prevents 429 Errors!)
    verbose=True
)

# --- 4. TASKS ---
analysis_task = Task(
    # Reduced to 3 topics to ensure it finishes without error
    description="Create a list of 3 critical DSA topics for a new junior dev.",
    expected_output="List of 3 topics",
    agent=manager_agent
)

creation_task = Task(
    description=(
        "Create a training plan. Search for 1 Youtube URL and 1 LeetCode URL for each topic. "
        "If the search fails, just write 'Link not found' and move on."
    ),
    expected_output="A text file with the plan.",
    agent=teacher_agent,
    output_file="new_hire_training_plan.txt"
)

# --- 5. CREW EXECUTION ---
my_crew = Crew(
    agents=[manager_agent, teacher_agent],
    tasks=[analysis_task, creation_task],
    process=Process.sequential
)

print("### STARTING AGENTS (Safe Mode) ###")
my_crew.kickoff()
print("### DONE ###")