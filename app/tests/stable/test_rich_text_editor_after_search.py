"""Rich text editors must still work after the AJAX filter has replaced the fields on the page."""

import shutil
import subprocess

import pytest
from bs4 import BeautifulSoup
from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import Client
from django_scopes import scope, scopes_disabled

from eventyay.base.models import Submission, Team


@pytest.fixture
def reviewer_client(event):
    reviewer = get_user_model().objects.create_user(
        email='reviewer@example.org', password='reviewerpass123', fullname='Rita Reviewer'
    )
    with scopes_disabled():
        team = Team.objects.create(organizer=event.organizer, name='Reviewers', all_events=True, is_reviewer=True)
        team.members.add(reviewer)
    client = Client()
    client.force_login(reviewer)
    return client


@pytest.mark.django_db
def test_search_on_the_bulk_review_page_replaces_the_comment_editors(reviewer_client, event):
    """The page relies on the loader to start the editors in the replaced results."""
    with scope(event=event):
        Submission.objects.create(
            title='Plain talk', event=event, submission_type=event.cfp.default_type, content_locale='en'
        )

    response = reviewer_client.get(f'{event.orga_urls.reviews}bulk/')

    assert response.status_code == 200
    page = BeautifulSoup(response.content, 'html.parser')
    assert page.select_one('form.filter-form')
    assert page.select_one('[data-ajax-results-region] [data-tiptap-wrapper] textarea[data-tiptap-profile]')
    assert page.select_one('script[src*="tiptapLoader"][data-tiptap-js]')


def run_loader(checks):
    node = shutil.which('node')
    assert node, 'Node.js is required to test tiptapLoader.js.'
    script = r"""
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const [path, checks] = process.argv.slice(1);
const listeners = {};
const fields = [{ name: 'first', editor: false }];
const addedScripts = [];
const loader = { dataset: { tiptapJs: '/editor.js', tiptapCss: '/editor.css' } };

global.window = {};
global.document = {
    readyState: 'complete',
    currentScript: null,
    head: { appendChild: (element) => { if (element.src) addedScripts.push(element.src); } },
    createElement: () => ({}),
    querySelector: (selector) => (selector === 'textarea[data-tiptap-profile]' ? fields[0] ?? null : null),
    querySelectorAll: (selector) => (selector.startsWith('script') ? [loader] : []),
    addEventListener: (type, fn) => { (listeners[type] ??= []).push(fn); },
};
// Like the real bundle: starts the editors that are missing, once when it loads and on each init().
const loadEditorBundle = () => {
    const init = () => fields.forEach((field) => { field.editor = true; });
    init();
    window.eventyayTiptap = { init };
};
const search = (...names) => {
    fields.splice(0, fields.length, ...names.map((name) => ({ name, editor: false })));
    (listeners['eventyay:ajax-results-replaced'] ?? []).forEach((fn) => fn({ detail: {} }));
};
const withoutEditor = () => fields.filter((field) => !field.editor).map((field) => field.name);

vm.runInThisContext(fs.readFileSync(path, 'utf8'), { filename: path });
assert.deepStrictEqual(addedScripts, ['/editor.js']);
vm.runInThisContext(`(assert, loadEditorBundle, search, withoutEditor, addedScripts) => {${checks}}`)(
    assert, loadEditorBundle, search, withoutEditor, addedScripts,
);
"""
    path = finders.find('common/js/tiptapLoader.js')
    return subprocess.run([node, '-e', script, path, checks], capture_output=True, text=True, check=False)


def test_editors_start_in_replaced_results():
    result = run_loader("""
        loadEditorBundle();
        search('second', 'third');
        assert.deepStrictEqual(withoutEditor(), []);
        search('fourth');
        assert.deepStrictEqual(withoutEditor(), []);
        assert.deepStrictEqual(addedScripts, ['/editor.js'], 'the bundle is loaded only once');
    """)

    assert result.returncode == 0, result.stderr


def test_search_before_the_editor_bundle_has_loaded():
    result = run_loader("""
        search('second');
        loadEditorBundle();
        assert.deepStrictEqual(withoutEditor(), []);
    """)

    assert result.returncode == 0, result.stderr
