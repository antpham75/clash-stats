from flask import Flask, render_template, request, redirect, url_for, jsonify
from collections import defaultdict
import requests, json
import threading
import psycopg2
import psycopg2.extras
import hashlib
from datetime import datetime, timezone, timedelta
import time
from psycopg2.extensions import connection
from card_slots import CARD_SLOTS
import os
from dotenv import load_dotenv
from standard_levels import RARITY_EXTRA_LEVELS




# classic challenge, ranked 1v1, ladder, classic 1v1
ALLOWED_GAME_MODE_IDS = {72000474, 72000450, 72000006, 72000065}


load_dotenv()

API_TOKEN = os.getenv("API_TOKEN")
DB_PASSWORD = os.getenv("DB_PASSWORD")

conn = psycopg2.connect(
    dbname="new_clash_db",
    user="postgres",
    password=DB_PASSWORD,
    host="localhost",
    port=5432
)

app = Flask(__name__)




# API functions -----------------------------------------------------------------------------------

def req_api_player_profile(tag) -> dict | None:
    encoded_tag = tag.replace("#", "%23")
    url = f"https://api.clashroyale.com/v1/players/{encoded_tag}"
    headers = {"Authorization": f"Bearer {API_TOKEN}"}
    response = requests.get(url, headers=headers)

    if response.status_code != 200:
        return None

    return response.json()

def req_api_battle_log(tag) -> dict | None:
    encoded_tag = tag.replace("#", "%23")
    url = f"https://api.clashroyale.com/v1/players/{encoded_tag}/battlelog"
    headers = {"Authorization": f"Bearer {API_TOKEN}"}
    response = requests.get(url, headers=headers)

    if response.status_code != 200:
        return None

    return response.json()


def get_card_type(card, slot_index) -> str:
    allowed_type = CARD_SLOTS[slot_index]

    if "maxEvolutionLevel" not in card or "evolutionLevel" not in card:
        return "normal"
    
    if card["evolutionLevel"] == 1:
        if allowed_type == "evolution" or allowed_type == "wild":
            return "evolution"
    
    if card["evolutionLevel"] == 2:
        if allowed_type == "hero" or allowed_type == "wild":
            return "hero"
    
    if card["evolutionLevel"] == 3:
        if allowed_type == "evolution":
            return "evolution"
        if allowed_type == "hero" or allowed_type == "wild":
            return "hero"
        
    return "normal"
        
    



# parsing functions

"""
[
    {
        name:
        iconUrl:
        rarity:
        level:
    },
    {}

]


"""
def extract_deck(deck_data) -> list[dict]:
    deck = []

    for slot, card in enumerate(deck_data):

        card_info = {}
        card_info["name"] = card["name"]
        
        card_info["rarity"] = card["rarity"]
        card_info["level"] = card["level"]

        
        if slot + 1 not in CARD_SLOTS:
            card_info["iconUrl"] = card["iconUrls"]["medium"]
        else:
            card_type = get_card_type(card, slot + 1)

            if card_type == "normal":
                card_info["iconUrl"] = card["iconUrls"]["medium"]
            elif card_type == "evolution":
                card_info["iconUrl"] = card["iconUrls"]["evolutionMedium"]
            elif card_type == "hero":
                card_info["iconUrl"] = card["iconUrls"]["heroMedium"]
        deck.append(card_info)

    return deck


def extract_player_data(response: dict):
    data = {}
    data["tag"] = response.get("tag", "")
    data["name"] = response.get("name", "")
    data["trophies"] = response.get("trophies", 0)
    data["expLevel"] = response.get("expLevel", 0)
    data["battleCount"] = response.get("battleCount")
    data["wins"] = response.get("wins")
    data["losses"] = response.get("losses")
    data["arenaName"] = response["arena"]["name"]
    data["clanName"] = response["clan"]["name"]
    data["clanRole"] = response["role"]
    data["deck"] = extract_deck(response["currentDeck"])
    return data
    
def parse_variant(card: dict) -> str:
    """
    Determines card variant (evolution, hero, or neither)
    """
    if "evolutionLevel" not in card:
        return "normal"
    
    if card["evolutionLevel"] == 1:
        return "evolution"
    
    if card["evolutionLevel"] == 2:
        return "hero"
    
    return "normal"





# db functions

def get_battle_log(conn, player_tag):
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            """
            SELECT b.*, gm.name AS game_mode_name
            FROM Battle b
            LEFT JOIN Game_Modes gm ON gm.id = b.game_mode_id
            WHERE b.player_tag = %s
            ORDER BY b.time DESC
            """,
            (player_tag,)
        )
        return cur.fetchall()


def get_all_players(conn) -> list:
    with conn.cursor() as cur:
        cur.execute("SELECT tag FROM Players")
        return [row[0] for row in cur.fetchall()]



# request recent battle data of every player stored and store it in db
def store_battle(conn, player_tag: str, battle: dict):
    """
    Parses a single battle dict from the CR API and inserts it
    into the Battle and Battle_Cards tables.
    """

    game_mode_id = battle.get("gameMode", {}).get("id", None)

    if game_mode_id not in ALLOWED_GAME_MODE_IDS:
        return
    

    team = battle.get("team", [{}])[0]
    opponent = battle.get("opponent", [{}])[0]

    battle_tag = team.get("tag", "")
    
    if battle_tag != player_tag:
        print("Player tag did not match player tag found in battle")
        print(json.dumps(battle, indent=3))
        return
    
    opponent_tag = opponent.get("tag", "")
    player_name = team.get("name", "")
    opponent_name = opponent.get("name", "")

    player_elixir_leaked = team.get("elixirLeaked", None)
    opponent_elixir_leaked = opponent.get("elixirLeaked", None)

    battle_time_str = battle.get("battleTime", "")
    battle_time = datetime.strptime(battle_time_str, "%Y%m%dT%H%M%S.%fZ").replace(tzinfo=timezone.utc)

    player_crowns = team.get("crowns", 0)
    opponent_crowns = opponent.get("crowns", 0)
    is_win = player_crowns > opponent_crowns

    player_cards = team.get("cards", [])
    opponent_cards = opponent.get("cards", [])

    with conn.cursor() as cur:
        # Insert battle, skip if this exact battle already exists
        cur.execute(
            """
            INSERT INTO Battle (game_mode_id, player_tag, player_name, opponent_tag, opponent_name, time, is_win, player_crowns, opponent_crowns, player_elixir_leaked, opponent_elixir_leaked)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (player_tag, opponent_tag, time) DO NOTHING
            RETURNING id
            """,
            (game_mode_id, player_tag, player_name, opponent_tag, opponent_name, battle_time, is_win, player_crowns, opponent_crowns, player_elixir_leaked, opponent_elixir_leaked)
        )

        result = cur.fetchone() # Resulting battle_id generated by db
 
        # If None, the battle already existed
        if result is None:
            return
        
        battle_id = result[0]

        # Insert all 8 player cards and 8 opponent cards
        card_rows = [
            (battle_id, str(card["id"]), True, card.get("level", 1) + RARITY_EXTRA_LEVELS.get(card["rarity"], 0), parse_variant(card))
            for card in player_cards
        ] + [
            (battle_id, str(card["id"]), False, card.get("level", 1) + RARITY_EXTRA_LEVELS.get(card["rarity"], 0), parse_variant(card))
            for card in opponent_cards
        ]

        cur.executemany(
            """
            INSERT INTO Battle_Cards (battle_id, card_id, is_player, card_level, variant)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT DO NOTHING
            """,
            card_rows
        )

    conn.commit()


def fetch_and_store_all_battles(conn):
    players = get_all_players(conn)

    for player_tag in players:
        try:
            print(f"Fetching battles for {player_tag}...")
            battles = req_api_battle_log(player_tag)

            if battles is None:
                print("CR API failed to retrieve battles.")
                return
            
            for battle in battles:
                store_battle(conn, player_tag, battle)

            # Update last_fetched timestamp for this player
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE Players SET last_fetched = NOW() WHERE tag = %s",
                    (player_tag,)
                )
            conn.commit()

        except Exception as e:
            print(f"Unexpected error for {player_tag}: {e}")
            conn.rollback()



def get_record(conn, player_tag: str, days: int = 30) -> dict:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            """
            SELECT
                COUNT(*) FILTER (WHERE is_win = TRUE)  AS wins,
                COUNT(*) FILTER (WHERE is_win = FALSE) AS losses
            FROM Battle
            WHERE player_tag = %s AND time >= %s
            """,
            (player_tag, since)
        )
    
        return cur.fetchone()

# Positive value means player is leaking more elixir than opponent
def get_avg_elixir_leak_diff(conn, player_tag: str, days: int = 30) -> dict:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            """
            SELECT ROUND(AVG(player_elixir_leaked - opponent_elixir_leaked)::NUMERIC, 2) AS avg_elixir_leak_diff
            FROM Battle
            WHERE player_tag = %s AND time >= %s
            """,
            (player_tag, since)
        )
        return cur.fetchone()

def get_avg_level_diff(conn, player_tag: str, days: int = 30) -> dict:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            """
            SELECT
                ROUND(AVG(card_level) FILTER (WHERE is_player = TRUE)::NUMERIC, 2)  AS avg_player_card_level,
                ROUND(AVG(card_level) FILTER (WHERE is_player = FALSE)::NUMERIC, 2) AS avg_opponent_card_level,
                ROUND((AVG(card_level) FILTER (WHERE is_player = TRUE) -
                AVG(card_level) FILTER (WHERE is_player = FALSE))::NUMERIC, 2)      AS avg_card_level_diff
            FROM Battle_Cards bc
            JOIN Battle b ON bc.battle_id = b.id
            WHERE b.player_tag = %s AND b.time >= %s
            """,
            (player_tag, since)
        )
        
        return cur.fetchone()
    


def get_card_encounter_stats(conn, player_tag: str, days: int = 30) -> dict:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            """
            WITH card_freq AS (
                SELECT
                    c.card_id,
                    c.name,
                    c.type,
                    c.is_win_con,
                    c.normal_icon_url,
                    c.evolution_icon_url,
                    c.hero_icon_url,
                    COUNT(*) AS frequency
                FROM Battle_Cards bc
                JOIN Battle b ON bc.battle_id = b.id
                JOIN Cards c ON bc.card_id = c.card_id
                WHERE b.player_tag = %s
                  AND b.time >= %s
                  AND bc.is_player = FALSE
                GROUP BY c.card_id, c.name, c.type, c.is_win_con,
                         c.normal_icon_url, c.evolution_icon_url, c.hero_icon_url
            ),
            ranked AS (
                SELECT *,
                    ROW_NUMBER() OVER (ORDER BY frequency DESC)                                          AS rank_all_desc,
                    ROW_NUMBER() OVER (ORDER BY frequency ASC)                                           AS rank_all_asc,
                    ROW_NUMBER() OVER (PARTITION BY type ORDER BY frequency DESC)                        AS rank_type_desc,
                    ROW_NUMBER() OVER (PARTITION BY type ORDER BY frequency ASC)                         AS rank_type_asc,
                    ROW_NUMBER() OVER (PARTITION BY is_win_con ORDER BY frequency DESC)                  AS rank_wincon_desc,
                    ROW_NUMBER() OVER (PARTITION BY is_win_con ORDER BY frequency ASC)                   AS rank_wincon_asc
                FROM card_freq
            )
            SELECT * FROM ranked
            WHERE rank_all_desc = 1
               OR rank_all_asc = 1
               OR rank_type_desc = 1
               OR rank_type_asc = 1
               OR (is_win_con = TRUE AND (rank_wincon_desc = 1 OR rank_wincon_asc = 1))
            """,
            (player_tag, since)
        )
        rows = cur.fetchall()

    stats = {}
    for row in rows:
        if row["rank_all_desc"] == 1:
            stats["most_encountered_card"] = row
        if row["rank_all_asc"] == 1:
            stats["least_encountered_card"] = row
        if row["type"] == "troop":
            if row["rank_type_desc"] == 1:
                stats["most_encountered_troop"] = row
            if row["rank_type_asc"] == 1:
                stats["least_encountered_troop"] = row
        if row["type"] == "building":
            if row["rank_type_desc"] == 1:
                stats["most_encountered_building"] = row
            if row["rank_type_asc"] == 1:
                stats["least_encountered_building"] = row
        if row["type"] == "spell":
            if row["rank_type_desc"] == 1:
                stats["most_encountered_spell"] = row
            if row["rank_type_asc"] == 1:
                stats["least_encountered_spell"] = row
        if row["is_win_con"]:
            if row["rank_wincon_desc"] == 1:
                stats["most_encountered_win_con"] = row
            if row["rank_wincon_asc"] == 1:
                stats["least_encountered_win_con"] = row

    return stats


def get_elixir_cost_stats(conn, player_tag: str, days: int = 30) -> dict:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            """
            WITH battle_avgs AS (
                SELECT
                    b.id,
                    b.is_win,
                    AVG(c.elixir_cost) FILTER (WHERE bc.is_player = FALSE) AS opponent_avg_elixir,
                    AVG(c.elixir_cost) FILTER (WHERE bc.is_player = TRUE)  AS player_avg_elixir
                FROM Battle b
                JOIN Battle_Cards bc ON bc.battle_id = b.id
                JOIN Cards c ON c.card_id = bc.card_id
                WHERE b.player_tag = %s
                  AND b.time >= %s
                GROUP BY b.id, b.is_win
            )
            SELECT
                ROUND(AVG(opponent_avg_elixir) FILTER (WHERE is_win = FALSE)::NUMERIC, 2) AS avg_elixir_cost_lost_to,

                COUNT(*) FILTER (WHERE opponent_avg_elixir >= 0 AND opponent_avg_elixir < 2)  AS total_0_2,
                ROUND(100.0 * COUNT(*) FILTER (WHERE opponent_avg_elixir >= 0 AND opponent_avg_elixir < 2 AND is_win = TRUE)
                    / NULLIF(COUNT(*) FILTER (WHERE opponent_avg_elixir >= 0 AND opponent_avg_elixir < 2), 0), 1) AS winrate_0_2,

                COUNT(*) FILTER (WHERE opponent_avg_elixir >= 2 AND opponent_avg_elixir < 4)  AS total_2_4,
                ROUND(100.0 * COUNT(*) FILTER (WHERE opponent_avg_elixir >= 2 AND opponent_avg_elixir < 4 AND is_win = TRUE)
                    / NULLIF(COUNT(*) FILTER (WHERE opponent_avg_elixir >= 2 AND opponent_avg_elixir < 4), 0), 1) AS winrate_2_4,

                COUNT(*) FILTER (WHERE opponent_avg_elixir >= 4 AND opponent_avg_elixir < 6)  AS total_4_6,
                ROUND(100.0 * COUNT(*) FILTER (WHERE opponent_avg_elixir >= 4 AND opponent_avg_elixir < 6 AND is_win = TRUE)
                    / NULLIF(COUNT(*) FILTER (WHERE opponent_avg_elixir >= 4 AND opponent_avg_elixir < 6), 0), 1) AS winrate_4_6,

                COUNT(*) FILTER (WHERE opponent_avg_elixir >= 6 AND opponent_avg_elixir < 8)  AS total_6_8,
                ROUND(100.0 * COUNT(*) FILTER (WHERE opponent_avg_elixir >= 6 AND opponent_avg_elixir < 8 AND is_win = TRUE)
                    / NULLIF(COUNT(*) FILTER (WHERE opponent_avg_elixir >= 6 AND opponent_avg_elixir < 8), 0), 1) AS winrate_6_8

            FROM battle_avgs
            """,
            (player_tag, since)
        )
        return cur.fetchone()


# Player must have gone against the card at least 5 times in order for it to be considered.
def get_winrate_by_card_type(conn, player_tag: str, days: int = 30):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            """
            WITH card_record AS (
                SELECT
                    c.card_id,
                    c.name,
                    c.type,
                    c.is_win_con,
                    c.normal_icon_url,
                    c.evolution_icon_url,
                    c.hero_icon_url,
                    COUNT(*) AS total_battles,
                    ROUND(
                        100.0 * COUNT(*) FILTER (WHERE b.is_win = TRUE)
                        / NULLIF(COUNT(*), 0)
                    , 1) AS win_rate
                FROM Battle_Cards bc
                JOIN Battle b ON bc.battle_id = b.id
                JOIN Cards c ON bc.card_id = c.card_id
                WHERE b.player_tag = %s
                  AND b.time >= %s
                  AND bc.is_player = FALSE
                GROUP BY c.card_id, c.name, c.type, c.is_win_con,
                         c.normal_icon_url, c.evolution_icon_url, c.hero_icon_url
                HAVING COUNT(*) >= 5
            ),
            ranked AS (
                SELECT *,
                    ROW_NUMBER() OVER (PARTITION BY type ORDER BY win_rate DESC)       AS rank_type_best,
                    ROW_NUMBER() OVER (PARTITION BY type ORDER BY win_rate ASC)        AS rank_type_worst,
                    ROW_NUMBER() OVER (PARTITION BY is_win_con ORDER BY win_rate DESC) AS rank_wincon_best,
                    ROW_NUMBER() OVER (PARTITION BY is_win_con ORDER BY win_rate ASC)  AS rank_wincon_worst
                FROM card_record
            )
            SELECT * FROM ranked
            WHERE rank_type_best = 1
               OR rank_type_worst = 1
               OR (is_win_con = TRUE AND (rank_wincon_best = 1 OR rank_wincon_worst = 1))
            """,
            (player_tag, since)
        )
        rows = cur.fetchall()

    stats = {}
    for row in rows:
        if row["type"] == "troop":
            if row["rank_type_best"] == 1:
                stats["best_winrate_vs_troop"] = row
            if row["rank_type_worst"] == 1:
                stats["worst_winrate_vs_troop"] = row
        if row["type"] == "building":
            if row["rank_type_best"] == 1:
                stats["best_winrate_vs_building"] = row
            if row["rank_type_worst"] == 1:
                stats["worst_winrate_vs_building"] = row
        if row["type"] == "spell":
            if row["rank_type_best"] == 1:
                stats["best_winrate_vs_spell"] = row
            if row["rank_type_worst"] == 1:
                stats["worst_winrate_vs_spell"] = row
        if row["is_win_con"]:
            if row["rank_wincon_best"] == 1:
                stats["best_winrate_vs_win_con"] = row
            if row["rank_wincon_worst"] == 1:
                stats["worst_winrate_vs_win_con"] = row

    return stats

# Player must have gone against the evolution at least 5 times for it to be considered
def get_winrate_vs_evolutions(conn, player_tag: str, days: int = 30):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            """
            WITH card_record AS (
                SELECT
                    c.card_id,
                    c.name,
                    c.evolution_icon_url,
                    COUNT(*) AS total_battles,
                    ROUND(
                        100.0 * COUNT(*) FILTER (WHERE b.is_win = TRUE)
                        / NULLIF(COUNT(*), 0)
                    , 1) AS win_rate
                FROM Battle_Cards bc
                JOIN Battle b ON bc.battle_id = b.id
                JOIN Cards c ON bc.card_id = c.card_id
                WHERE b.player_tag = %s
                  AND b.time >= %s
                  AND bc.is_player = FALSE
                  AND bc.variant = 'evolution'
                GROUP BY c.card_id, c.name, c.evolution_icon_url
                HAVING COUNT(*) >= 5
            )
            SELECT *,
                ROW_NUMBER() OVER (ORDER BY win_rate DESC) AS rank_best,
                ROW_NUMBER() OVER (ORDER BY win_rate ASC)  AS rank_worst
            FROM card_record
            """,
            (player_tag, since)
        )
        rows = cur.fetchall()

    stats = {
        "best_winrate_vs_evolutions": [],
        "worst_winrate_vs_evolutions": []
    }
    for row in rows:
        if row["rank_best"] <= 3:
            stats["best_winrate_vs_evolutions"].append(row)
        if row["rank_worst"] <= 3:
            stats["worst_winrate_vs_evolutions"].append(row)

    stats["best_winrate_vs_evolutions"].sort(key=lambda x: x["rank_best"])
    stats["worst_winrate_vs_evolutions"].sort(key=lambda x: x["rank_worst"])

    return stats
    


# routes ------------------------------------------------------------------------------------------

@app.route("/", methods=["GET"])
def index():
    tag = request.args.get("tag")

    if not tag:
        return render_template("index.html")

    return redirect(url_for("player_profile", player_tag=tag))
    
   

@app.route("/player/<player_tag>") 
def player_profile(player_tag):      # Flask auto passes in the value from <player_tag> into player_tag parameter
    data = req_api_player_profile(player_tag)

    if data is None:
        return render_template("index.html", error="Invalid player tag")
    
    new_data = extract_player_data(data)
    return render_template("player_profile.html", player=new_data)

@app.route("/player/<player_tag>/battle-log")
def battle_log(player_tag):
    battles = get_battle_log(conn, player_tag)

    # For each battle, fetch the player and opponent cards
    battles_with_cards = []
    for battle in battles:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT bc.is_player, bc.card_level, bc.variant,
                       c.name, c.normal_icon_url, c.evolution_icon_url, c.hero_icon_url
                FROM Battle_Cards bc
                JOIN Cards c ON c.card_id = bc.card_id
                WHERE bc.battle_id = %s
                """,
                (battle["id"],)
            )
            cards = cur.fetchall()

        player_cards = [c for c in cards if c["is_player"]]
        opponent_cards = [c for c in cards if not c["is_player"]]

        battles_with_cards.append({
            **battle,
            "player_cards": player_cards,
            "opponent_cards": opponent_cards
        })

    return render_template("battle_log.html", battles=battles_with_cards)


@app.route("/player/<player_tag>/stats")
def player_stats(player_tag):
    record = get_record(conn, player_tag)
    card_level_data = get_avg_level_diff(conn, player_tag)
    card_encounter_stats = get_card_encounter_stats(conn, player_tag)
    avg_elixir_leak_diff = get_avg_elixir_leak_diff(conn, player_tag)
    elixir_cost_stats = get_elixir_cost_stats(conn, player_tag)
    winrate_by_card_type = get_winrate_by_card_type(conn, player_tag)
    winrate_vs_evolutions = get_winrate_vs_evolutions(conn, player_tag)
    stats = {
        **record,
        **card_level_data,
        **card_encounter_stats,
        **avg_elixir_leak_diff,
        **elixir_cost_stats,
        "card_encounters": card_encounter_stats,
        **winrate_by_card_type,
        "winrate_vs_evolutions": winrate_vs_evolutions
    }
    return render_template("player_stats.html", stats=stats, player_tag=player_tag)



if __name__ == "__main__":



    fetch_and_store_all_battles(conn)




    app.run(debug=True)

