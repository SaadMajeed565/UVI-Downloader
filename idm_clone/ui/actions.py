"""Action dispatch for the download list.

Keeps the delegate free of app logic: it resolves a hit zone to a name and
hands it here, and we call back into the owning view's controller.
"""

_ACTIVE = ("downloading", "connecting", "queued", "resuming")
_RESUMABLE = ("paused",)


def available(name, task):
    s = task.status
    if name == "pause":
        return s in _ACTIVE or s in _RESUMABLE
    if name == "cancel":
        return s not in ("completed", "cancelled")
    if name in ("open", "folder"):
        return s == "completed"
    if name == "check":
        return True
    return False


def run(view, name, task):
    ctl = getattr(view, "controller", None)
    if ctl is None:
        return
    if name == "check":
        ctl.toggle_checked(task)
    elif name == "pause":
        ctl.toggle_pause(task)
    elif name == "cancel":
        ctl.cancel_task(task)
    elif name == "open":
        ctl.open_file(task)
    elif name == "folder":
        ctl.open_folder(task)


def label_for(name, task):
    s = task.status
    if name == "pause":
        return "Resume" if s in _RESUMABLE else "Pause"
    if name == "cancel":
        return "Cancel"
    if name == "open":
        return "Open file"
    if name == "folder":
        return "Show in folder"
    return name
