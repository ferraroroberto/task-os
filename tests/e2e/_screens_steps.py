"""Story 09's last legs — a screenshot pasted into a comment (#1022) or edited out of
and into one (#1025).

A task with a folder takes a pasted image: it waits as a thumbnail above the
comment field, goes with the comment, is filed in ``<folder>/screens`` and shows
under the comment. A task with no folder refuses the paste and writes nothing.
List views never request an image. A file moved away leaves a "missing" tile and
the comment. Deleting the comment removes the file (to the Recycle Bin) and its
rows. The phone has an attach button instead of a paste.

Editing a comment takes more screenshots and drops wrong ones: one Save applies
the text, the removals and the additions together; Escape or Cancel leaves the
files and the rows as they were.
"""

from __future__ import annotations

import base64
import io
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import Browser, Page, expect

from tests.e2e._geometry import assert_no_horizontal_overflow
from tests.e2e._port_pool import get_json, post_json, post_status
from tests.e2e.conftest import hold_toasts, shot

DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}

GATE = "Replace the garden gate"
ROOFER = "Call the roofer"
HINGES = "Order the gate hinges"
FENCE = "Repaint the fence"

_PASTE = """([b64, name, field]) => {
  const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
  const data = new DataTransfer();
  data.items.add(new File([bytes], name, { type: 'image/png' }));
  const box = document.querySelector('#taskDrawer ' + (field || '.comment-input'));
  box.focus();
  box.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }));
}"""


def _screenshot(title: str, colour: str) -> bytes:
    """A synthetic window: a title bar, a few lines of text and a coloured block."""
    img = Image.new("RGB", (640, 400), "#f4f6f8")
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, 640, 36), fill="#24292f")
    draw.text((14, 12), title, fill="#ffffff")
    for i in range(5):
        draw.rectangle((24, 64 + i * 28, 360 - i * 30, 76 + i * 28), fill="#c9d1d9")
    draw.rectangle((400, 64, 616, 360), fill=colour)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _open(page: Page, base: str, task_id: int, title: str) -> None:
    """Open the task's drawer and wait for it to be that task's: a paste sent while the
    drawer still shows the previous task would land in the wrong composer."""
    page.goto(base + "/#task/" + str(task_id))
    expect(page.locator("#taskDrawer")).to_be_visible()
    expect(page.locator("#drawerTitle")).to_have_value(title)


def _loaded(page: Page, count: int) -> None:
    """Every thumbnail the open task shows has really decoded."""
    imgs = page.locator("#taskDrawer .comment-screen img")
    expect(imgs).to_have_count(count)
    page.wait_for_function(
        "n => Array.from(document.querySelectorAll('#taskDrawer .comment-screen img')).filter(i => i.naturalWidth > 0).length === n",
        arg=count,
    )


def paste_a_screenshot(browser: Browser, base: str, od: Path, shots: Path) -> None:
    folder = "{onedrive}/house/garden"
    garden = od / "house" / "garden"
    task = post_json(base, "/api/tasks", {"title": GATE, "folder_ref": folder, "priority": "medium"})
    bare = post_json(base, "/api/tasks", {"title": ROOFER, "priority": "low"})
    sheet = post_json(base, f"/api/tasks/{task['id']}/comments", {"body": "Measured both posts, the gap is 92 cm."})
    assert sheet["screens"] == []

    # list views never ask for an image
    ctx = browser.new_context(viewport=DESKTOP, color_scheme="light")
    page = ctx.new_page()
    asked: list[str] = []
    page.on("request", lambda r: asked.append(r.url) if "/screens/" in r.url else None)

    # 1. paste: staged as a thumbnail above the field, nothing written yet
    _open(page, base, task["id"], GATE)
    page.evaluate(_PASTE, [_b64(_screenshot("Gate quote", "#2f81f7")), "image.png", None])
    staged = page.locator("#taskDrawer .comment-staged-item img")
    expect(staged).to_have_count(1)
    assert not (garden / "screens").exists()
    shot(page, shots / "story-09-folders-15-desktop.png")

    # 2. send: filed in <folder>/screens, shown under the comment, and nothing was asked for before
    page.locator("#taskDrawer .comment-input").fill("Quote from the fitter, page 1")
    page.locator("#taskDrawer .comment-input").press("Control+Enter")
    _loaded(page, 1)
    [filed] = list((garden / "screens").iterdir())
    assert filed.suffix == ".png" and filed.read_bytes()[:4] == b"\x89PNG", filed
    comments = get_json(base, f"/api/tasks/{task['id']}")["comments"]
    assert [len(c["screens"]) for c in comments] == [0, 1]
    assert comments[1]["screens"][0]["rel_path"] == "screens/" + filed.name
    expect(page.locator("#taskDrawer .comment-staged")).to_be_hidden()
    asked.clear()
    page.goto(base + "/")                                                     # a list view
    page.reload()
    page.wait_for_load_state("networkidle")
    assert asked == [], asked
    _open(page, base, task["id"], GATE)
    _loaded(page, 1)
    assert len(asked) == 1, asked                                             # opening the task is what asks
    shot(page, shots / "story-09-folders-16-desktop.png")

    # 3. a task with no folder refuses the paste, and nothing is written
    _open(page, base, bare["id"], ROOFER)
    hold_toasts(page)
    page.evaluate(_PASTE, [_b64(_screenshot("Roof", "#d29922")), "image.png", None])
    expect(page.locator("#toastHost .toast, .toast").filter(has_text="Set a folder on this task first").first).to_be_visible()
    expect(page.locator("#taskDrawer .comment-staged-item")).to_have_count(0)
    shot(page, shots / "story-09-folders-17-desktop.png")
    refused = post_json_status(base, bare["id"], _b64(_screenshot("Roof", "#d29922")))
    assert refused == 422, refused
    assert get_json(base, f"/api/tasks/{bare['id']}")["comments"] == []
    assert not list(od.rglob("screens")) or all(p.parent == garden for p in od.rglob("screens")), list(od.rglob("screens"))

    # 4. moved away outside the app: the comment stays, the screenshot reads as missing
    moved = filed.rename(garden / "moved-away.png")
    _open(page, base, task["id"], GATE)
    page.reload()                                                             # a fresh document: the browser's in-page image cache is not the file
    expect(page.locator("#taskDrawer .comment-screen-missing")).to_have_count(1)
    expect(page.locator("#taskDrawer .comment", has_text="Quote from the fitter")).to_have_count(1)
    ctx.close()
    dark = browser.new_context(viewport=DESKTOP, color_scheme="dark")
    page = dark.new_page()
    _open(page, base, task["id"], GATE)
    expect(page.locator("#taskDrawer .comment-screen-missing")).to_have_count(1)
    shot(page, shots / "story-09-folders-18-desktop.png")
    dark.close()
    moved.rename(garden / "screens" / filed.name)                             # put it back for the delete

    # 5. delete: the confirm names the Recycle Bin; the file and its rows go
    ctx = browser.new_context(viewport=DESKTOP, color_scheme="light")
    page = ctx.new_page()
    _open(page, base, task["id"], GATE)
    _loaded(page, 1)
    row = page.locator("#taskDrawer .comment", has_text="Quote from the fitter")
    row.locator(".comment-more").click()
    page.locator("[data-action='delete']").click()
    expect(page.locator(".confirm-dialog, [role=dialog]").filter(has_text="Recycle Bin").first).to_be_visible()
    shot(page, shots / "story-09-folders-19-desktop.png")
    page.get_by_role("button", name="Delete", exact=True).click()
    expect(page.locator("#taskDrawer .comment", has_text="Quote from the fitter")).to_have_count(0)
    assert not filed.exists(), filed
    assert [len(c["screens"]) for c in get_json(base, f"/api/tasks/{task['id']}")["comments"]] == [0]
    ctx.close()


def phone_attach(browser: Browser, base: str, od: Path, shots: Path) -> None:
    """The phone has no reliable image paste: the attach button in the field takes the file."""
    garden = od / "house" / "garden"
    task = post_json(base, "/api/tasks", {"title": HINGES, "folder_ref": "{onedrive}/house/garden"})
    phone = browser.new_context(viewport=PHONE, device_scale_factor=3, is_mobile=True, has_touch=True, color_scheme="light")
    p = phone.new_page()
    _open(p, base, task["id"], HINGES)
    attach = p.locator("#taskDrawer .comment-attach")
    expect(attach).to_be_visible()
    box = attach.bounding_box()
    assert box and box["width"] >= 44 and box["height"] >= 44, box
    p.locator("#taskDrawer .comment-composer input[type=file]").set_input_files(
        files=[{"name": "photo.png", "mimeType": "image/png", "buffer": _screenshot("Hinge catalogue", "#3fb950")}]
    )
    expect(p.locator("#taskDrawer .comment-staged-item img")).to_have_count(1)
    p.locator("#taskDrawer .comment-input").fill("This pair, 2 of them")
    assert_no_horizontal_overflow(p)
    shot(p, shots / "story-09-folders-20-phone.png")
    p.locator("#taskDrawer .comment-send").click()
    _loaded(p, 1)
    assert len(list((garden / "screens").iterdir())) == 1                      # the gate's first was recycled
    assert_no_horizontal_overflow(p)
    p.emulate_media(color_scheme="dark")
    p.evaluate("document.documentElement.dataset.theme = 'dark'")
    shot(p, shots / "story-09-folders-21-phone.png")
    phone.close()


def _files(folder: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted((folder / "screens").iterdir())}


def _rows(base: str, task_id: int) -> list[str]:
    [comment] = get_json(base, f"/api/tasks/{task_id}")["comments"]
    return [s["name"] for s in comment["screens"]]


def _edit(page: Page) -> None:
    page.locator("#taskDrawer .comment .comment-more").click()
    page.locator("[data-action='edit']").click()
    expect(page.locator("#taskDrawer .comment-edit")).to_be_focused()


def edit_screenshots(browser: Browser, base: str, od: Path, shots: Path) -> None:
    """A wrong screenshot is fixed in one edit: remove it, paste the right one, Save."""
    fence = od / "house" / "fence"
    fence.mkdir(parents=True)
    task = post_json(base, "/api/tasks", {"title": FENCE, "folder_ref": "{onedrive}/house/fence"})
    post_json(base, f"/api/tasks/{task['id']}/comments", {
        "body": "Paint sample and the north panel",
        "screens": [_b64(_screenshot("Wrong colour", "#cf222e")), _b64(_screenshot("North panel", "#2f81f7"))],
    })
    before, names = _files(fence), _rows(base, task["id"])
    staged = "#taskDrawer .comment-edit-wrap .comment-staged-item img"

    ctx = browser.new_context(viewport=DESKTOP, color_scheme="light")
    page = ctx.new_page()
    writes: list[str] = []
    page.on("request", lambda r: writes.append(r.url) if r.method == "PATCH" else None)
    _open(page, base, task["id"], FENCE)

    # 1. cancel: a removal and a paste, then Escape — no request, the disk and the rows as they were
    _edit(page)
    expect(page.locator(staged)).to_have_count(2)
    page.get_by_role("button", name="Remove screenshot " + names[0]).click()
    page.evaluate(_PASTE, [_b64(_screenshot("Discarded", "#d29922")), "image.png", ".comment-edit"])
    expect(page.locator(staged)).to_have_count(2)
    page.locator("#taskDrawer .comment-edit").press("Escape")
    _loaded(page, 2)
    expect(page.locator("#taskDrawer")).to_be_visible()
    assert writes == [] and _files(fence) == before and _rows(base, task["id"]) == names

    # 2. remove the wrong one and paste the right one; nothing moves until Save
    _edit(page)
    page.get_by_role("button", name="Remove screenshot " + names[0]).click()
    page.evaluate(_PASTE, [_b64(_screenshot("Right colour", "#3fb950")), "image.png", ".comment-edit"])
    page.locator("#taskDrawer .comment-edit").fill("Paint sample (the green one) and the north panel")
    expect(page.locator(staged)).to_have_count(2)
    page.wait_for_function("s => Array.from(document.querySelectorAll(s)).every(i => i.naturalWidth > 0)", arg=staged)
    assert writes == [] and _files(fence) == before
    shot(page, shots / "story-09-folders-22-desktop.png")
    page.emulate_media(color_scheme="dark")
    page.evaluate("document.documentElement.dataset.theme = 'dark'")
    shot(page, shots / "story-09-folders-23-desktop.png")
    page.emulate_media(color_scheme="light")
    page.evaluate("document.documentElement.dataset.theme = 'light'")
    page.locator("#taskDrawer .comment-edit").press("Control+Enter")
    expect(page.locator("#taskDrawer .comment-edit")).to_have_count(0)
    _loaded(page, 2)
    swapped = _rows(base, task["id"])
    assert swapped[0] == names[1] and swapped[1] not in names, (names, swapped)
    assert sorted(_files(fence)) == sorted(swapped), _files(fence).keys()      # the wrong one left the folder
    assert _files(fence)[names[1]] == before[names[1]]
    shot(page, shots / "story-09-folders-24-desktop.png")

    # 3. a removal alone: the file and its row go, the text and the other screenshot stay
    _edit(page)
    page.get_by_role("button", name="Remove screenshot " + swapped[1]).click()
    page.locator("#taskDrawer .comment-edit-save").click()
    expect(page.locator("#taskDrawer .comment-edit")).to_have_count(0)
    _loaded(page, 1)
    assert _rows(base, task["id"]) == [names[1]] and list(_files(fence)) == [names[1]]
    expect(page.locator("#taskDrawer .comment-body")).to_contain_text("Paint sample (the green one)")
    ctx.close()

    # 4. the phone: the editor's attach button ends the row of thumbnails
    phone = browser.new_context(viewport=PHONE, device_scale_factor=3, is_mobile=True, has_touch=True, color_scheme="light")
    p = phone.new_page()
    _open(p, base, task["id"], FENCE)
    _edit(p)
    attach = p.locator("#taskDrawer .comment-edit-wrap .comment-attach")
    box = attach.bounding_box()
    assert box and box["width"] >= 44 and box["height"] >= 44, box
    p.locator("#taskDrawer .comment-edit-wrap input[type=file]").set_input_files(
        files=[{"name": "photo.png", "mimeType": "image/png", "buffer": _screenshot("South panel", "#8250df")}]
    )
    p.get_by_role("button", name="Remove screenshot " + names[1]).click()
    expect(p.locator(staged)).to_have_count(1)
    p.wait_for_function("s => Array.from(document.querySelectorAll(s)).every(i => i.naturalWidth > 0)", arg=staged)
    assert_no_horizontal_overflow(p)
    shot(p, shots / "story-09-folders-25-phone.png")
    p.emulate_media(color_scheme="dark")
    p.evaluate("document.documentElement.dataset.theme = 'dark'")
    shot(p, shots / "story-09-folders-26-phone.png")
    p.locator("#taskDrawer .comment-edit-save").click()
    expect(p.locator("#taskDrawer .comment-edit")).to_have_count(0)
    _loaded(p, 1)
    assert _rows(base, task["id"]) == list(_files(fence)) and names[1] not in _files(fence)
    assert_no_horizontal_overflow(p)
    phone.close()


def post_json_status(base: str, task_id: int, b64: str) -> int:
    """The server's own refusal of a screenshot on a task with no folder."""
    return post_status(base, f"/api/tasks/{task_id}/comments", {"body": "x", "screens": [b64]})
