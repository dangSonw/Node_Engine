from time import monotonic

import pytest
from PySide6.QtCore import QUrl
from PySide6.QtTest import QTest

from editor.core.app_widgets import insert_widget
from editor.core.portable_layout import layout_html


@pytest.fixture
def saved_list(app, tmp_path, request):
    web = pytest.importorskip("PySide6.QtWebEngineCore")
    page = web.QWebEnginePage()
    markup, _ = insert_widget('<rml><body><input type="search" ne-filter="saved"/></body></rml>', "Editable saved list")
    markup = markup.replace('<ul>', '<ul id="saved">')
    html = layout_html(markup, "Records", tmp_path)

    def wait(check):
        deadline = monotonic() + 10
        while not check():
            assert monotonic() < deadline, "Timed out waiting for saved records"
            QTest.qWait(10)

    def js(code):
        results = []
        page.runJavaScript(code, 0, results.append)
        wait(lambda: len(results))
        return results[0]

    def restore():
        js("""{
            const backup = JSON.stringify({format:'NodeEngine.records', version:1, rows});
            const data = new DataTransfer();
            data.items.add(new File([backup], 'backup.json'));
            input.files = data.files;
            input.dispatchEvent(new Event('change'));
        }""")
        wait(lambda: js("document.querySelector('dialog').open"))
        js("document.querySelector('[value=Confirm]').click()")
        wait(lambda: js("rows.every((row,i) => list.children[i]?.dataset.recordId === row.id)"))

    try:
        host = request.node.name.replace("_", "-")
        page.setHtml(html, QUrl(f"https://{host}.test/"))
        wait(lambda: js("document.querySelector('[role=status]')?.textContent === '0 / 512'"))
        js("""
            const input = document.querySelector('[type=file]');
            const list = document.querySelector('[ne-records] ul');
            const rows = Array.from({length:512}, (_,i) => ({id:'r'+i, text:'Item '+i}));
        """)
        yield js, wait, restore
    finally:
        page.deleteLater()


def test_backup_reorder_moves_only_displaced_records(saved_list):
    js, _, restore = saved_list
    restore()
    js("""
        const original = Array.from(list.children);
        let moves = 0;
        new MutationObserver(changes => {
            for(const change of changes) moves += change.addedNodes.length;
        }).observe(list, {childList:true});
        rows.splice(504, 0, ...rows.splice(4, 1));
        rows[155].text = 'Renamed';
    """)
    restore()
    assert js("moves") == 1
    assert js("list.children[504] === original[4] && list.children[155] === original[156]")
    assert js("list.children[155].firstChild.data") == "Renamed "
    js("moves = 0; [rows[5], rows[503]] = [rows[503], rows[5]]")
    restore()
    assert js("moves") == 2
    assert js("list.children[5] === original[504] && list.children[503] === original[6]")


def test_backup_and_unchanged_edit_skip_redundant_io(saved_list):
    js, wait, restore = saved_list
    js("""
        const store = IDBObjectStore.prototype;
        const originalGet = store.get, originalPut = store.put;
        let reads = 0, writes = 0;
        store.get = function(...args) { reads++; return originalGet.apply(this, args); };
        store.put = function(...args) { writes++; return originalPut.apply(this, args); };
    """)
    restore()
    assert js("reads") == 0
    assert js("writes") == 1

    # An unchanged edit checks the latest snapshot, without rewriting 512 rows.
    js("""
        const field = document.querySelector('form [type=text]');
        const submitFirst = () => {
            list.querySelector('button').click();
            field.form.requestSubmit();
        };
        submitFirst();
    """)
    wait(lambda: js("field.value === ''"))
    assert js("reads") == 1
    assert js("writes") == 1

    # Simulate another window changing both the edited item and a neighbour.
    js("""
        const connection = indexedDB.open('nodeengine.portable.records');
        connection.onsuccess = () => {
            const db = connection.result;
            const txn = db.transaction('lists', 'readwrite');
            const changed = structuredClone(rows);
            changed[0].text = 'Other edit';
            changed[1].text = 'Neighbour';
            const key = list.closest('[ne-records]').getAttribute('ne-records');
            txn.objectStore('lists').put(changed, key);
            txn.oncomplete = () => { db.close(); submitFirst(); };
        };
    """)
    wait(lambda: js("list.children[1].firstChild.data === 'Neighbour '"))
    assert js("list.firstChild.firstChild.data === rows[0].text + ' '")
    assert js("reads") == 2
    assert js("writes") == 3


def test_failed_restore_keeps_the_committed_list(saved_list):
    js, wait, restore = saved_list
    restore()
    js("""
        const originalPut = IDBObjectStore.prototype.put;
        IDBObjectStore.prototype.put = () => { throw Error('Simulated write error'); };
        rows[0].text = 'Uncommitted';
    """)
    restore()
    wait(lambda: js("document.querySelector('[role=status]').textContent === 'Simulated write error'"))
    assert js("list.firstChild.firstChild.data") == "Item 0 "
    js("IDBObjectStore.prototype.put = originalPut; rows[0].text = 'Retry'")
    restore()
    wait(lambda: js("list.firstChild.firstChild.data === 'Retry '"))


def test_filter_survives_edits_and_restores(saved_list):
    js, wait, restore = saved_list
    restore()
    js("""
        const search = document.querySelector('[ne-filter]');
        search.value = 'Item 511';
        search.dispatchEvent(new Event('input'));
        const last = list.lastElementChild;
        const field = document.querySelector('form [type=text]');
        last.querySelector('button').click();
        field.value = 'Renamed';
        field.form.requestSubmit();
    """)
    wait(lambda: js("last.firstChild.data === 'Renamed '"))
    assert js("last.hidden && !list.querySelector('li:not([hidden])')")
    js("rows[0] = {id:'new', text:'New row'}")
    restore()
    assert js("!last.hidden && list.querySelectorAll('li:not([hidden])').length === 1")
    js("search.value='Delete'; search.dispatchEvent(new Event('input'))")
    assert js("!list.querySelector('li:not([hidden])')")


def test_pending_commit_preserves_new_draft_and_focus(saved_list):
    js, wait, restore = saved_list
    restore()
    js("""
        const field = document.querySelector('form [type=text]');
        const last = list.lastElementChild;
        list.firstChild.querySelector('button').click();
        field.value = 'First change';
        field.form.requestSubmit();
        last.querySelector('button').click();
        field.value = 'Bến tàu';
        field.dispatchEvent(new Event('input'));
    """)
    wait(lambda: js("list.firstChild.firstChild.data === 'First change '"))
    assert js("field.value === 'Bến tàu' && document.activeElement === field")
    js("field.form.requestSubmit()")
    wait(lambda: js("last.firstChild.data === 'Bến tàu ' && field.value === ''"))
    assert js("list.children.length === 512")


def test_delete_only_clears_the_removed_draft(saved_list):
    js, wait, restore = saved_list
    restore()
    js("""
        const field = document.querySelector('form [type=text]');
        const remove = item => {
            item.lastElementChild.click();
            document.querySelector('[value=Confirm]').click();
        };
        list.lastElementChild.firstElementChild.click();
        field.value = 'Việc đang sửa';
        remove(list.firstChild);
    """)
    wait(lambda: js("list.children.length === 511"))
    assert js("field.value === 'Việc đang sửa'")
    js("remove(list.lastElementChild)")
    wait(lambda: js("list.children.length === 510"))
    assert js("field.value === ''")
