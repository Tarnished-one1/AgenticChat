# Lumen

Lumen is a Django chat application with per-user conversation history, file attachments, and a Google Gemini backend. The browser presents a dark, responsive chat interface; Django handles authentication, persistence, ownership checks, uploads, and calls to Gemini.

## Screenshots

The screenshots below show the current interface. The source images are kept in the repository root.

### Sign in

![Lumen sign-in page](images/Capture.PNG)

### Create an account

![Lumen account registration page](images/register.PNG)

### Desktop conversation list and new conversation

![Lumen chat page with the conversation sidebar expanded](images/mainpage.PNG)

### Compact sidebar layout

![Lumen chat page with the sidebar collapsed](images/mainpage2.PNG)

### Open conversation with an attachment and assistant response

![Lumen conversation showing a user attachment and a formatted Gemini response](images/mainpage3.PNG)

## Features

- Django username and password registration, sign-in, and sign-out.
- A separate conversation list for each account.
- Text and file prompts sent to Gemini.
- Optional Google Search grounding, controlled by the `SEARCH_ENABLED` setting.
- Persistent transcripts, including message roles, text, and attachment details.
- Editing a user message and regenerating an assistant response; later messages are removed when a message is rerun.
- Authenticated attachment downloads.
- A small Markdown renderer for assistant responses, including headings, lists, tables, block quotes, fenced code, and safe HTTP(S)/mailto links.
- Responsive sidebar, keyboard shortcuts, pending file chips, and confirmation dialogs.

## Technology

- Python and Django
- SQLite for local application data
- Google Gen AI Python SDK for Gemini Interactions and file uploads
- Django templates, plain JavaScript, and CSS

The pinned Python dependencies are listed in [`requirements.txt`](requirements.txt). The project uses Django's built-in user model and authentication views; it does not define a custom user model.

## Project layout

```text
agent/
  settings.py             Django configuration, SQLite, media, and environment settings
  urls.py                 Admin, Django authentication, and chat URL inclusion
  asgi.py / wsgi.py       ASGI and WSGI entry points
chat/
  models.py               Chat, Messages, Attachment, and file cleanup signal
  views.py                Authentication, chat APIs, Gemini integration, and reruns
  urls.py                 Named application routes
  tests.py                Django tests with a fake Gemini client
  migrations/             Schema changes over time
  templates/
    chat/chatpage.html    Main chat shell
    registration/         Login, signup, and shared account layout
  static/chat/
    chat.js               Browser state, fetch calls, and Markdown rendering
    chat.css              Chat layout and visual styling
    auth.css              Sign-in and registration styling
media/                    Local uploaded attachment files (created/used at runtime)
manage.py                 Django command-line entry point
requirements.txt          Pinned Python dependencies
```

## Setup

### Requirements

- Python compatible with the pinned dependencies in `requirements.txt`.
- A Google Gemini API key with access to the configured model.

### Install dependencies

From the project directory, create and activate a virtual environment, then install the requirements. For example, in PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

On macOS or Linux, the activation command is `source .venv/bin/activate`.

### Configure environment

Create a local `.env` file in the project root. `agent/settings.py` loads it at startup. Set:

```dotenv
API_KEY=your_google_gemini_api_key
SEARCH_ENABLED=false
```

Set `SEARCH_ENABLED=true` to expose the Web search option and allow search grounding when the user selects it. When false, the option is disabled in the interface and search is not requested. Keep `.env` private; it is ignored by Git.

### Prepare and run the application

```powershell
python manage.py migrate
python manage.py runserver
```

Open `http://127.0.0.1:8000/`. The root page requires a signed-in user; use the create-account link on the sign-in page to register. Django's admin is available at `/admin/` for a configured staff account.

The project settings use SQLite (`db.sqlite3`) and local media storage under `media/`. In the current settings, `DEBUG` is enabled and media serving is wired for debug mode; these are local-development settings, not a production deployment configuration.

## User workflow

1. **Register or sign in.** Registration uses Django's `UserCreationForm`. On successful signup, the new user is logged in and redirected to the chat page. Django's built-in auth URL set supplies the login and logout endpoints.
2. **Start or select a conversation.** The root page loads the signed-in user's chats, ordered by most recently updated. Selecting a chat fetches its transcript. “New chat” clears the current view; the database row is created only after the first successful model response.
3. **Compose a prompt.** Submit text, one or more supported files, or both. Enter submits; Shift+Enter adds a newline. The file picker allows up to five files, and each file is limited to 20 MiB. Supported extensions are PDF, TXT, Markdown, CSV, XML, DOCX, XLSX, and PPTX.
4. **Optionally enable Web search.** The browser adds `search=on` only when the checkbox is selected. The server additionally checks `SEARCH_ENABLED`, so search is used only when both conditions are true.
5. **Receive and save the response.** The interface shows the user message optimistically. After the request succeeds, it loads the saved transcript from the server, which replaces the optimistic view with persisted message IDs and attachment links. On request failure, the draft and selected files are restored.
6. **Continue, edit, regenerate, or delete.** Follow-up prompts continue the existing Gemini interaction when possible. Editing a user message or regenerating its following assistant answer reruns the conversation from that user message and discards later messages. Deleting a chat deletes its messages and attachment records; attachment files are removed after commit.

## Request and persistence flow

### New prompt and follow-up

The browser posts multipart form data to `/chat/`. It includes the message text, repeated `files` fields, the optional `search` flag, and `chat_id` for an existing conversation. Django checks the authenticated user, validates the message and files, uploads file bytes to Gemini, then constructs input content from the text and uploaded Gemini file references.

For a new conversation, Django uses the text (or first filename) as the initial title, truncated to 100 characters. It calls Gemini before creating database rows. A successful, nonempty response is saved inside a database transaction: the chat's latest interaction ID, the user message, attachment metadata, and assistant message are persisted together. Model or upload failures return an error without saving a partial conversation.

For an existing conversation, the view first fetches it with both its primary key and the current user. Its stored `last_interaction_id` is passed to Gemini as `previous_interaction_id`, allowing the provider to continue that conversation.

### Rebuilding context after a stale Gemini interaction

The transcript in SQLite is the durable record. If continuation using the stored Gemini interaction ID fails with an HTTP-like status of 400, 403, or 404, the server rebuilds a sequence of Gemini interaction steps from the database and retries without the stale ID. User messages are reconstructed with their text and attachments; assistant messages are reconstructed as text outputs. Attachments in this path are uploaded again from local storage. Other provider errors are treated as model-call failures.

### Edit and regenerate

Both operations identify the relevant user message and use only messages with lower IDs as prior history. The selected message's attachments are uploaded again, and Gemini is asked for a new response. Once Gemini returns a nonempty reply, a transaction locks the chat, verifies the message still belongs to it, deletes all messages with higher IDs, and saves the replacement assistant response and latest interaction ID. Editing also replaces the selected user message text. Regeneration keeps its existing text. If the selected message or chat disappeared during the external model call, the operation returns a conflict response rather than applying the result to a missing conversation.

### Attachments

The browser's accepted extensions are mirrored by server-side extension-to-MIME validation. The server enforces the five-file and 20 MiB-per-file limits, uploads the file content to Gemini, then rewinds each uploaded file before saving it through Django's file storage. The `Attachment` row stores the message relationship, local file, original name, MIME type, size, and Gemini file reference.

Transcript responses contain attachment names, MIME types, and application download URLs. The download view checks that the attachment's chat belongs to the requesting user and streams the local file as an attachment. A post-delete signal schedules physical file deletion on transaction commit so database rollback does not prematurely remove the file.

## Data model

| Model | Purpose | Important fields and relationships |
| --- | --- | --- |
| `Chat` | A conversation owned by one Django user. | `user`, `title`, `last_interaction_id`, creation/update timestamps. Ordered by most recently updated, with a user/update index. |
| `Messages` | One user or assistant turn in a chat. | `chat`, `role`, `content`, optional `interaction_id`, creation timestamp. A chat exposes its turns through `message`; default model ordering is newest first, while transcript and context code explicitly order by ID. |
| `Attachment` | A file attached to a message. | `message`, local `file`, original filename, MIME type, size, and optional Gemini file reference. Deleting its message cascades to the attachment row. |

The migration sequence records the schema evolution: initial chats, messages, message interaction IDs, attachments, user ownership, and the attachment model rename. Apply migrations with `python manage.py migrate` when setting up a database.

## Routes

The application routes are defined in [`chat/urls.py`](chat/urls.py), with project-level routes in [`agent/urls.py`](agent/urls.py).

| Method | Path | Name | Purpose |
| --- | --- | --- | --- |
| GET | `/` | `check` | Render the signed-in user's chat page. |
| GET/POST | `/account/login/` | `login` | Django sign-in view. |
| POST | `/account/logout/` | `logout` | Django sign-out view. |
| GET/POST | `/signup/` | `signup` | Register and sign in a new user. |
| POST | `/chat/` | `chat` | Validate prompt/files, call Gemini, and save the turn. |
| GET | `/chat/<chat_id>/messages/` | `chat_messages` | Return a user's transcript and attachment URLs as JSON. |
| POST | `/chat/<chat_id>/delete/` | `delete_chat` | Delete an owned chat. |
| POST | `/message/<message_id>/edit/` | `edit_msg` | Replace a user message and rerun from it. |
| POST | `/message/<message_id>/regenerate/` | `regenerate_msg` | Rerun the user message immediately before an assistant message. |
| GET | `/attachment/<attachment_id>/` | `attachment` | Download an owned attachment. |
| GET | `/admin/` | Django admin | Django administration site. |

The chat APIs use JSON for responses and errors. Unauthenticated API calls return 401; invalid input returns 400; Gemini upload/model failures return 502; and a chat/message removed during a rerun can return 409. Regular page views use Django's login redirect behavior.

## Browser implementation

[`chat/templates/chat/chatpage.html`](chat/templates/chat/chatpage.html) provides the chat structure, CSRF tokens, and URL templates as `data-*` attributes. [`chat/static/chat/chat.js`](chat/static/chat/chat.js) fills the page and calls those routes without a front-end framework.

The script maintains the active chat ID, pending files, edit target, and a busy flag. A single delegated click listener handles message actions and chat history controls. Transcript loading maps database roles to the user and assistant presentation. User content and filenames are assigned through `textContent`; assistant Markdown is parsed into DOM elements, and links are limited to HTTP, HTTPS, and mailto schemes. This avoids inserting the raw assistant string as HTML.

The desktop sidebar can be collapsed and its preference is stored in `localStorage`. On narrower screens it becomes a slide-in navigation panel. Ctrl+K or Cmd+K starts a new chat, Escape closes the mobile sidebar, and Enter submits the composer unless Shift is held. CSS for the chat and account pages lives in `chat/static/chat/chat.css` and `chat/static/chat/auth.css`.

## Tests

The existing Django test suite is in [`chat/tests.py`](chat/tests.py). It patches the Gemini client with an in-memory fake, so its model calls do not consume API quota. The tests cover rebuilding expired interaction context, edit/regenerate truncation, attachment privacy and file cleanup, and isolation between users. Run the suite with:

```powershell
python manage.py test
```

## Important configuration notes

- `API_KEY` is read when the Gemini client is created. A missing or invalid key causes model requests to fail.
- `SEARCH_ENABLED` defaults to false when absent. Search also requires the user to select the UI option.
- The configured model name and Gemini Search tool are in `chat/views.py` (`MODEL_NAME` and `TOOLS`).
- The development settings currently set `DEBUG = True`, leave `ALLOWED_HOSTS` empty, use a hard-coded development `SECRET_KEY`, and use SQLite. Review Django deployment settings before exposing this app publicly.
- `MEDIA_ROOT` is local disk storage. A deployment needs persistent storage and a deliberate policy for private uploaded files.
- The settings file defines `MAILERS`; it does not configure Django's standard `EMAIL_BACKEND` setting. Current signup does not require email confirmation.

## Current scope

This repository contains the Django application and its local assets. It does not include a separate API service, JavaScript package/build pipeline, or production deployment configuration. The README describes the behavior currently implemented in the source files.
