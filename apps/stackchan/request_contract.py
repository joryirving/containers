"""OpenClaw chat-completion request contract for the voice channel."""


def prepare_voice_request(chat_completion_params, session_key, request_prefix):
    """Tag the latest user payload and route it to the persistent OpenClaw session."""
    messages = chat_completion_params["messages"]
    user_message = next(
        (message for message in reversed(messages) if message.get("role") == "user"),
        None,
    )
    if user_message is not None:
        content = user_message["content"]
        if isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text":
                    item["text"] = request_prefix + " " + item.get("text", "")
                    break
            else:
                content.append({"type": "text", "text": request_prefix})
        elif content is None:
            user_message["content"] = request_prefix
        else:
            user_message["content"] = request_prefix + " " + content

    # OpenClaw owns the transcript, so only the latest user turn is required.
    chat_completion_params["messages"] = [
        message for message in messages if message.get("role") == "user"
    ][-1:]
    chat_completion_params["extra_headers"] = {
        "x-openclaw-session-key": session_key
    }
    return chat_completion_params
