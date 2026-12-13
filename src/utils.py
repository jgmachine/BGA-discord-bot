import re
import html


# Function to extract the game ID from a URL
def extractGameId(url):
    match = re.search(r"table=(\d+)", url)
    if match:
        return match.group(1)
    return None


def convertHtmlEntitiesToCharacters(inputString):
    # Check if the string contains any HTML entities
    if "&" in inputString:
        # Convert HTML entities to characters
        return html.unescape(inputString)
    else:
        # No HTML entities found, return the original string
        return inputString


def joinPlayerIds(player_ids):
    """Store a list of BGA player ids in the game_data.active_player_id column."""
    return ",".join(str(p) for p in player_ids)


def splitPlayerIds(value):
    """Read game_data.active_player_id back into a list of id strings.

    Older rows hold a single integer id.
    """
    if value is None or value == "":
        return []
    return [p for p in str(value).split(",") if p and p != "0"]


def playersToNotify(current, previous):
    """Players to ping when the set of players to act changes from previous to current.

    Nobody is pinged when the set only shrinks (someone in a simultaneous phase
    finished), so players already waiting don't get pinged again for the same turn.
    """
    if set(current) <= set(previous):
        return []
    return list(current)
