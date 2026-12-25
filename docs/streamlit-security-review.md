# Streamlit security review

## Scope

The review inventoried the MaintiDoc checkout and scanned its 84 Python files, including operator scripts and tests. It inspected 62 code cells in the six notebooks and checked the Streamlit, Docker and ignore configuration. The checkout currently has no `pages/` directory. Runtime databases, virtual environments, generated archives and temporary artifacts were outside the source audit.

## Findings and changes

| Finding | Assessment | Change |
|---|---|---|
| Protected exports and images used Streamlit's shared media URLs | A person holding a still-live file URL could fetch its content without MaintiDoc checking the session that generated it. This affects PDF copies, result traces, images and privacy exports. | Downloads have a session-bound URL, a short lifetime and private response headers. The server validates the session and document scope before delivery. Image previews travel with the authenticated Streamlit page. |
| Documentary UI retained a guest fallback at its direct entry point | The canonical portal already checked authentication. A standalone or accidentally mounted documentary entry point could load the library as the demonstration user. | The documentary and workflow entry points require a validated principal. The fixture-only renderer requires a separate, explicit invocation and is disabled in the authenticated server. An explicit router registers the portal page. |
| Initial visits opened the identity database and ran its purge routine | Anonymous visits could initiate maintenance writes. Invalid link and login submissions also performed unnecessary work. | Login and the notice can render without opening the database. Cookie validation opens it read-only. Purge remains an operator or scheduled command. Malformed input is rejected before database and password hashing work. Public account actions retain the minimum lookups and writes they need. |
| Password verification could complete across a concurrent reset | A verification started under an old password could be followed by session creation after the password had changed. | Session creation checks the password digest again inside the write transaction. Password input and concurrent hashing are bounded. Errors are generic for invalid credentials. |

Streamlit documents the media URLs as bearer handles. Its explicit navigation API also replaces legacy directory-based page discovery. [Streamlit media design](https://github.com/streamlit/streamlit/blob/develop/specs/2026-08-28-agent-app-interface/product-spec.md) · [Streamlit navigation](https://docs.streamlit.io/develop/api-reference/navigation/st.navigation)

## Entry points and data access

The portal exposes seven protected views across administrator and maintenance roles. Administration, Consultation des tickets and Paramètres require the administrator role. Mon compte and Confidentialité use the verified current account. Mes tickets checks the equipment and ticket scope. Assistant documentaire checks the principal again before opening the library. Workflow polling and queued work revalidate access before opening the workflow store. Public entry points cover login, the published notice, invitation activation and password recovery.

No `st.connection` call was found. The SQLite audit traced widget values, query parameters and model inputs to binding parameters. Remaining assembled statements use fixed schema, role or table-presence fragments defined in Python. The cleanup table names and privacy read filter were rewritten as fixed statements. No user-controlled SQL interpolation was found.

The production Python processes use fixed commands or argument vectors. OCR receives validated images as bytes or generated paths. The workflow worker receives typed data through JSON, and MCP selects from a fixed set of local stdio tools. The Docker health check uses a fixed shell script. No application `eval` or `exec` was found. One test executes a repository notebook cell by design.

## Code and deployment exposure

The reviewed configuration binds Streamlit and Qdrant to loopback. Static serving is disabled, browser traceback details are suppressed and the published notice is the only intentional public document in the UI. The review found no application route that serves the Python source or `.env`. The downloaded-file finding concerns data previously sent through the application, including protected documents. Local filesystem access and deployment or proxy configuration remain separate trust boundaries. Qdrant must stay private or be protected independently when moved off this Mac.

## Regression coverage

`tests/test_public_access.py` uses AppTest against the mounted router. It checks visits targeting each protected view, blank and malformed credentials, invalid invitation and reset links, the public notice and the standalone documentary entry point. Sentinels fail tests if those public UI cases open protected resources. Browser-route tests verify download denial without a cookie, isolation across accounts, permission checks at download time and denial after revocation.
