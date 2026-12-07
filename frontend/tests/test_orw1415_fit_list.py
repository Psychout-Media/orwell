"""ORW-1415 S1: a window that is not in the fit guard's list fails and is named."""
import _fit_surfaces as s


def test_every_kit_window_and_sheet_is_in_the_fit_guards_list():
    made = s.kit_create_ids(s.app_sources())
    missing = sorted("%s (%s)" % (i, f) for i, f in made.items() if i not in s.SURFACES)
    assert not missing, "not in tests/_fit_surfaces.py SURFACES, so the fit guard never opens it: " + ", ".join(missing)


def test_the_list_holds_no_window_that_is_gone():
    gone = sorted(set(s.SURFACES) - set(s.kit_create_ids(s.app_sources())) - s.NOT_KIT)
    assert not gone, "listed in SURFACES but no create call makes them: " + ", ".join(gone)


def test_the_scanner_reads_literal_constant_and_aliased_ids_and_names_what_it_cannot_read():
    src = {
        "a.js": "window.OrwellWindowKit.create({\n  id: 'lit-one', title: 'x' });",
        "b.js": "const ID = 'by-const';\nwindow.OrwellSheetKit.create({ id: ID, anchored: true });",
        "c.js": "const Kit = typeof window !== 'undefined' ? window.OrwellWindowKit : null;\nKit.create({\n  // note\n  id: 'aliased' });",
        "d.js": "window.OrwellWindowKit.create({ id: makeId(), title: 'x' });",
        "e.js": "window.OrwellNoticeKit.create({ id: 'a-notice' });",
    }
    assert set(s.kit_create_ids(src)) == {"lit-one", "by-const", "aliased", "?d.js:1"}
