# Speaking-Agent

A voice-based AI assistant and coding helper powered by Google's Gemini models. It supports natural voice conversations, tool calling, workspace file operations, web search, weather lookup, and conversation history.

## Features

- **Voice assistant:** Talk naturally and receive spoken responses.
- **Gemini-powered:** Uses Gemini with API key rotation and retry handling.
- **Tool calling:** Supports multiple tools and iterative execution.
- **File management:** Read, create, edit, and delete workspace files.
- **User confirmation:** Sensitive file operations require approval.
- **Web search:** Optional Tavily integration for current information.
- **Conversation history:** Stores conversations in MongoDB and supports resuming them.

## Architecture

The application is organized into focused modules:

| Module | Responsibility |
| --- | --- |
| `app/` | Application entry point and CLI arguments |
| `core/` | Configuration, logging, and shared errors |
| `database/` | MongoDB client and conversation persistence |
| `llms/` | Gemini client, generation, history, context, and usage tracking |
| `models/` | Pydantic schemas and data models |
| `prompts/` | System and TTS prompts |
| `search/` | Search provider abstraction and result formatting |
| `speech/` | Microphone input, STT, TTS, and audio playback |
| `tools/` | Tool registry, validation, execution, filesystem, weather, and web search |
| `workflow/` | Conversation loop, iterative tool execution, confirmation, and persistence |
| `tests/` | Automated tests |
| `scripts/` | Evaluation, smoke tests, and development utilities |
| `playground/` | User workspace accessible to filesystem tools |

### Tool execution flow

1. User speaks into the microphone.
2. Speech is transcribed into text.
3. Gemini receives the input, conversation context, and available tool definitions.
4. Tool arguments are validated using Pydantic.
5. The requested tool executes, or asks for confirmation when required.
6. Tool results are returned to Gemini for follow-up reasoning.
7. The assistant generates and speaks its final response.
8. Conversation data and execution metadata are persisted to MongoDB.

## Prerequisites

Before setting up the application, make sure you have:

- **Python 3.12** installed.
- **Windows** operating system.
- **Google AI Studio account** with a Gemini API key.
- **MongoDB Atlas account** with a database user and connection credentials.
- **Microphone and speakers/headphones** for voice interaction.
- **Tavily account and API key** (optional, required for web search).

## Installation

Clone the repository:

```powershell
git clone https://github.com/MGhayaz/Speaking-Agent.git
cd Speaking-Agent
```

Create and activate a virtual environment:

```powershell
py -3.12 -m venv .speak
.\.speak\Scripts\Activate.ps1
```

Upgrade pip and install the development dependencies:

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
```

For an application-only installation, use:

```powershell
python -m pip install -r requirements.txt
```

## Configuration

Create a `.env` file in the repository root.

```env
# Gemini
GOOGLE_API_KEY=your_google_api_key

# Workspace
WORKING_DIRECTORY=./playground

# MongoDB
MONGODB_CONNECTION_ID=your_mongodb_username
MONGODB_CONNECTION_PASSWORD=your_mongodb_password

# Optional: Tavily web search
TAVILY_API_KEY=your_tavily_api_key
```

Alternatively, multiple Gemini API keys can be supplied through `GEMINI_KEYS` as a JSON array:

```env
GEMINI_KEYS=["your_first_key","your_second_key"]
```

`GOOGLE_API_KEY` can be used when only one key is available.

### Configuration notes

- `WORKING_DIRECTORY` points to the folder the assistant can access. For example, `./playground` uses the repository's playground folder.
- The configured workspace folder becomes the assistant's virtual root `/`. For example, `/notes/todo.txt` refers to `playground/notes/todo.txt`.
- MongoDB credentials are required for application configuration.
- Web search is enabled only when `TAVILY_API_KEY` is configured and web search is enabled in application settings.
- Model names, timeouts, retry limits, and context budgets are managed in `core/config.py`.
- Never commit `.env` or expose API keys and database credentials.

## Running the application

Start a new conversation:

```powershell
python -m app.main
```

Resume the latest conversation:

```powershell
python -m app.main --resume
```

Resume a specific conversation:

```powershell
python -m app.main --resume conv_xxxxxxxxxxxx
```

### Viewing conversation history

You can view your stored conversations through **MongoDB Compass**:

1. Connect Compass using your MongoDB Atlas connection details.
2. Open the `speaking_agent_conversation_logs` database.
3. Open the `turns` collection.
4. Browse the stored conversation documents, including messages, tool calls, and usage information.

### MongoDB indexes

Before using the application extensively, create the recommended indexes once.

The index creation commands are currently commented out at the bottom of `database/mongodb_client.py`.

Uncomment and execute them once to create indexes for:

- Conversation ID and turn index.
- Tool name and execution status.
- Conversation creation timestamp.

After successful creation, comment the commands again so they are not executed on every application startup.

## Available tools

| Tool | Description | Confirmation |
| --- | --- | --- |
| `weather` | Get current weather for a city | No |
| `list_files` | List workspace files and directories | No |
| `read_file` | Read a UTF-8 text file | No |
| `write_file` | Create or overwrite a file | Overwrite requires confirmation |
| `edit_file` | Replace an exact text segment in a file | Yes |
| `delete_path` | Delete a file or directory | Yes |
| `end_session` | End the conversation | No |
| `web_search` | Search current web information using Tavily | No |

Filesystem tools operate within the configured workspace. Paths are workspace-relative and use `/` as the virtual root.

## Testing

Install the development dependencies first:

```powershell
python -m pip install -r requirements-dev.txt
```

The development requirements file includes the main application dependencies and pytest.

Run the complete test suite:

```powershell
python -m pytest -q
```

Check installed dependency compatibility:

```powershell
python -m pip check
```

Run the Gemini smoke test:

```powershell
python -m scripts.llm_smoke
```

The smoke test makes real Gemini API calls, so it requires valid API credentials and may consume API quota.

## Security considerations

- Tool arguments are validated against Pydantic schemas before execution.
- Filesystem operations are restricted to the configured workspace using virtual filesystem mode.
- File overwrites, edits, and deletions require confirmation.
- Web search results are treated as untrusted information and are not allowed to override system instructions.
- API keys and MongoDB credentials are loaded through environment-based configuration.
- Tool execution errors are normalized instead of being allowed to crash the conversation loop.

## Project status

Speaking-Agent is an actively developed personal AI assistant project. Its architecture separates speech handling, LLM interaction, tool execution, workflow orchestration, configuration, and persistence to make future development and testing easier.
