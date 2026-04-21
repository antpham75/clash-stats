# Clash Royale Stats Tracker

A Flask web application that tracks and analyzes Clash Royale player battle history using the official Clash Royale API and a PostgreSQL database.

## Features

- **Player Profiles** — Look up any player by tag to view their current deck, trophies, clan info, and overall stats.
- **Battle Log** — View stored battle history with full card details for both the player and their opponent.
- **Player Stats** — Deep performance analytics over a configurable time window (default: 30 days), including:
  - Win/loss record
  - Average card level differential vs. opponents
  - Elixir leak comparison
  - Win rate vs. different opponent deck elixir cost ranges
  - Most/least encountered cards by type (troop, building, spell) and win condition
  - Best/worst win rates against specific cards and evolutions

## Tech Stack

- **Backend:** Python, Flask, Flask-CORS
- **Database:** PostgreSQL (via psycopg2)
- **External API:** [Clash Royale API](https://developer.clashroyale.com/)

## Project Structure

```
├── app.py                  # Main Flask app — routes, API calls, DB queries
├── card_groups.py          # Sets defining win conditions, spells, and buildings
├── card_slots.py           # Maps deck slot positions to card types (evolution, hero, wild)
├── standard_levels.py      # Rarity-based level offsets for normalized card level comparisons
└── allowed_battle_ids.py   # Whitelisted game mode IDs

```

## Setup

### Prerequisites

- Python 3.10+
- PostgreSQL
- A Clash Royale API token from [developer.clashroyale.com](https://developer.clashroyale.com/)

### Installation

1. **Clone the repository**
   ```bash
   git clone <your-repo-url>
   cd <repo-folder>
   ```

2. **Install dependencies**
   ```bash
   pip install flask flask-cors psycopg2-binary requests python-dotenv
   ```

3. **Configure environment variables**

   Create a `.env` file in the project root:
   ```
   API_TOKEN=your_clash_royale_api_token
   DB_PASSWORD=your_postgres_password
   ```

4. **Set up the PostgreSQL database**

   Create a database named `new_clash_db` and run your schema migrations to create the following tables:
   - `Players` — tracked player tags
   - `Battle` — battle results per player
   - `Battle_Cards` — individual card entries per battle
   - `Cards` — card metadata (name, type, icon URLs, elixir cost, etc.)
   - `Game_Modes` — game mode ID to name mapping

5. **Run the app**
   ```bash
   python app.py
   ```

   On startup, the app will fetch and store the latest battles for all players in the `Players` table, then launch the Flask development server at `http://127.0.0.1:5000`.

## Routes

| Route | Description |
|---|---|
| `GET /` | Home page with player tag search |
| `GET /player/<tag>` | Player profile pulled live from the CR API |
| `GET /player/<tag>/battle-log` | Stored battle history from the database |
| `GET /player/<tag>/stats` | Aggregated performance stats |

## Game Modes Tracked

Only battles from the following game modes are stored:

| Mode | ID |
|---|---|
| Classic Challenge | 72000474 |
| Ranked 1v1 | 72000450 |
| Ladder | 72000006 |
| Classic 1v1 | 72000065 |



