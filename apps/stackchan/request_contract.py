"""Chat-completion request shaping for the voice channel."""


def prepare_voice_request(chat_completion_params, session_key=None, request_prefix=""):
    """Tag the latest user turn; route to a persistent session when configured."""
    messages = chat_completion_params["messages"]
    user_message = next(
        (message for message in reversed(messages) if message.get("role") == "user"),
        None,
    )
    if user_message is not None:
        _prefix_content(user_message, request_prefix)

    if session_key:
        chat_completion_params["messages"] = [user_message] if user_message else []
        chat_completion_params["extra_headers"] = {
            "x-openclaw-session-key": session_key
        }
    return chat_completion_params


def _prefix_content(user_message, prefix):
    if not prefix:
        return
    content = user_message.get("content")
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                item["text"] = f"{prefix} {item.get('text', '')}".strip()
                break
        else:
            content.append({"type": "text", "text": prefix})
    elif content is None:
        user_message["content"] = prefix
    else:
        user_message["content"] = f"{prefix} {content}".strip()
