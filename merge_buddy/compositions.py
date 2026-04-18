from itertools import combinations
from troop_traits import TROOP_TRAITS
from flask import Blueprint, request, jsonify

composition_bp = Blueprint("compositions", __name__)


# TODO: give priority to full 4/4 comps?!!!! these should appear at the top no matter their score.
# TODO: EXCLUDE BONUSES FROM BEING SCORED ie goblin
TRAITS = [
    "Noble",
    "Tank",
    "Clan",
    "Marksman",
    "Goblin",
    "Assassin",
    "Warrior",
    "Undead",
    "Dragon",
    "Fire",
    "Hinder",
    "Titan",
    "Superstar",
    "Ace"
]

def score_bonuses(bonuses: dict, excluded_traits: set | None) -> int:
    if excluded_traits is None:
        excluded_traits = set()

    score = 0
    for trait, value in bonuses.items():

        if trait in excluded_traits:
            continue

        if value == 1:
            score += 1
        elif value == 2:
            score += 3 # Weighted higher than two separate tier-1 bonuses
    return score

def calculate_bonuses(full_comp: list) -> dict:
    trait_freq =  {trait: 0 for trait in TRAITS}
    bonuses =     {trait: 0 for trait in TRAITS}

    for troop in full_comp:
        for trait in TROOP_TRAITS[troop]:

            trait_freq[trait] += 1

            if trait_freq[trait] == 2:
                trait_freq[trait] = 0
                bonuses[trait] += 1

    return {trait: bonus for trait, bonus in bonuses.items() if bonus > 0}


def get_top_compositions(locked_troops: list, excluded_traits: set | None = None, target_size=6, top_n=5):
    """
    Given already-locked troops, find the best compositions 
    of target_size that include all locked troops.
    
    e.g. locked = ["Archer Queen", "Valkyrie"], target_size = 4
    → returns the best 5 ways to complete a 4-troop comp with those two locked in
    """
    locked_set = set(locked_troops)
    slots_to_fill = target_size - len(locked_troops)

    if slots_to_fill < 0:
        return []  # Target size is smaller than what's already locked

    # Only consider troops not already locked
    available_troops = [t for t in TROOP_TRAITS if t not in locked_set]

    # Generate every possible combination to fill the remaining slots
    results = []
    for combo in combinations(available_troops, slots_to_fill):
        full_comp = locked_troops + list(combo)
        bonuses = calculate_bonuses(full_comp)
        score = score_bonuses(bonuses, excluded_traits=excluded_traits)

        results.append({
            "troops": full_comp,
            "added_troops": list(combo),  # Just the new additions, for display
            "bonuses": bonuses,
            "score": score
        })

    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:top_n]



if __name__ == "__main__":
    results = get_top_compositions(locked_troops=["Archer Queen"], excluded_traits={"Goblin"}, target_size=6, top_n=100)
    for r in results:
        print(f"Troops: {r['troops']}")
        print(f"Score: {r['score']}")
        print(f"Bonuses: {r['bonuses']}")
        print()
    


@composition_bp.route("/api/composition-state", methods=["POST"])
def composition_state():
    data = request.get_json()

    locked_troops = data.get("locked_troops", [])
    excluded_traits = set(data.get("excluded_traits", []))
    max_size = data.get("max_size", 7)
    top_n = data.get("top_n", 5)

    response = {
        "locked_troops": locked_troops,
        "previews": {}
    }


    for target_size in range(len(locked_troops) + 1, max_size + 1):
        response["previews"][target_size] = get_top_compositions(
            locked_troops=locked_troops,
            excluded_traits=excluded_traits,
            target_size=target_size,
            top_n=top_n
    )
        
    return jsonify(response)