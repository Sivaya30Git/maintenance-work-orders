"""Standard work order used whenever the foundation model cannot be used safely.

The text is fixed and reviewed by people. It contains no generated content.
"""


def template_work_order(machine_id, priority):
    return {
        "machine_id": machine_id,
        "priority": priority,
        "title": f"Inspect {machine_id}: elevated failure risk",
        "summary": (
            "The failure-risk model flagged this machine. No AI-written summary is available, "
            "so read the operator's original notes before assigning the job."
        ),
        "recommended_checks": [
            "Inspect the cutting tool for wear or damage",
            "Check the cooling system and airflow",
            "Check the spindle and drive for unusual load, noise or heat",
            "Compare current sensor readings with the machine's normal range",
        ],
        "safety_precautions": [
            "Isolate the machine and apply lockout/tagout before starting",
            "Confirm that all movement has stopped before opening any guard",
        ],
    }
