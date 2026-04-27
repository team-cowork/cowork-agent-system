from core.config import config


def can_use_registered_repo(repo_id: str, user_id: str, channel_id: str) -> bool:
    repo = config.repos.get(repo_id)
    if repo is None:
        return False
    if channel_id not in repo.allowed_channels:
        return False
    # empty allowed_users means all users in the allowed channels
    if repo.allowed_users and user_id not in repo.allowed_users:
        return False
    return True


def can_use_dynamic_url(user_id: str, channel_id: str) -> bool:
    if channel_id not in config.dynamic_url_channels:
        return False
    if config.dynamic_url_users and user_id not in config.dynamic_url_users:
        return False
    return True


def find_repo_for_channel(channel_id: str, user_id: str) -> str | None:
    """Return the URL of the first pre-registered repo accessible from this channel."""
    for repo in config.repos.values():
        if can_use_registered_repo(repo.id, user_id, channel_id):
            return repo.url
    return None
