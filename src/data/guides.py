# Only the navigation visible in the supplied Zavik screenshots is confirmed.
# The remaining steps should be checked against the live product.
GUIDES = (
    {
        "id": "profile-picture",
        "title": "How to change your profile picture",
        "searchTerms": "update profile photo, upload avatar, change my picture",
        "steps": [
            "Click your name or avatar in the top-right corner.",
            "Select My profile.",
            "On the My Profile page, click the camera icon next to your profile picture.",
            "If prompted to choose an image, select the photo you want to use.",
        ],
        "note": (
            "The navigation and camera icon are visible in the supplied screenshots. "
            "The image-selection and final save screens have not been verified."
        ),
    },
    {
        "id": "apply-leave",
        "title": "How to apply for leave",
        "searchTerms": "request leave, apply for time off, submit leave request",
        "steps": [
            "Open your Dashboard.",
            "Find the Quick Actions section.",
            "Click Apply for Leave.",
        ],
        "note": (
            "The Apply for Leave button is visible in the supplied screenshot. "
            "Follow the request form shown by Zavik; the form fields and submission "
            "steps have not been verified."
        ),
    },
)


def guide_records(tenant_ids):
    records = []
    for tenant_id in sorted(tenant_ids):
        for guide in GUIDES:
            records.append({
                "_id": f"{tenant_id}:{guide['id']}",
                "tenantId": tenant_id,
                "title": guide["title"],
                "searchTerms": guide["searchTerms"],
                "steps": guide["steps"],
                "note": guide["note"],
                "accessGroup": "common",
            })
    return records


def guide_answer(guide):
    steps = "\n".join(
        f"{number}. {step}"
        for number, step in enumerate(guide["steps"], start=1)
    )
    note = guide.get("note")
    return f"{steps}\n\nNote: {note}" if note else steps
