"""The filter bar on the bulk review page must work like the one on the review dashboard."""

import shutil
import subprocess

import pytest
from bs4 import BeautifulSoup
from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import Client
from django_scopes import scope, scopes_disabled

from eventyay.base.models import Submission, SubmissionStates, Team


PAGES_WITH_THE_STATE_FILTER = ['submissions', 'reviews', 'bulk']


@pytest.fixture
def client(event):
    organiser = get_user_model().objects.create_user(
        email='organiser@example.org', password='organiserpass123', fullname='Olga Organiser'
    )
    with scopes_disabled():
        team = Team.objects.create(
            organizer=event.organizer,
            name='Team',
            all_events=True,
            is_reviewer=True,
            can_change_submissions=True,
        )
        team.members.add(organiser)
    client = Client()
    client.force_login(organiser)
    return client


@pytest.fixture
def submissions(event):
    with scope(event=event):
        for title, pending_state in (('Plain talk', None), ('Pending talk', SubmissionStates.ACCEPTED)):
            Submission.objects.create(
                title=title,
                event=event,
                submission_type=event.cfp.default_type,
                content_locale='en',
                pending_state=pending_state,
            )


def get_page(client, event, page, **params):
    urls = {
        'submissions': event.orga_urls.submissions,
        'reviews': event.orga_urls.reviews,
        'bulk': f'{event.orga_urls.reviews}bulk/',
    }
    response = client.get(urls[page], params)
    assert response.status_code == 200
    return BeautifulSoup(response.content, 'html.parser')


@pytest.mark.django_db
def test_columns_menu_is_only_on_the_review_dashboard(client, event, submissions):
    assert get_page(client, event, 'reviews').select_one('#column-select')
    assert not get_page(client, event, 'bulk').select_one('#column-select')


@pytest.mark.django_db
@pytest.mark.parametrize('page', PAGES_WITH_THE_STATE_FILTER)
def test_pending_filter_names_the_state_field_of_its_form(client, event, submissions, page):
    form = get_page(client, event, page).select_one('form.filter-form')

    state_field = form.find(id=form.select_one('#pending')['data-state-field'])

    assert state_field.name == 'select'
    assert state_field['name'].endswith('state')


def scripts_that_do_not_wait(page):
    return {script['src'] for script in page.head.select('script[src]') if not script.has_attr('defer')}


@pytest.mark.django_db
def test_bulk_review_page_defers_the_filter_script(client, event, submissions):
    """The script uses ``onReady`` from base.js, which is deferred, so it has to be deferred too."""
    dashboard = get_page(client, event, 'reviews')
    bulk = get_page(client, event, 'bulk')

    assert scripts_that_do_not_wait(bulk) <= scripts_that_do_not_wait(dashboard)


@pytest.mark.django_db
def test_bulk_review_page_can_leave_out_pending_proposals(client, event, submissions):
    page = get_page(client, event, 'bulk', **{'filter-state': 'submitted', 'filter-pending_state__isnull': 'on'})

    titles = [link.get_text(strip=True) for link in page.select('tbody tr td:first-child a')]
    assert titles == ['Plain talk']


@pytest.mark.parametrize('state_field_id', ['id_state', 'id_filter-state'])
def test_pending_filter_appears_once_a_state_is_chosen(state_field_id):
    node = shutil.which('node')
    assert node, 'Node.js is required to test submission_filter.js.'
    script = r"""
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const [path, fieldId] = process.argv.slice(1);
const listeners = {};
const field = { value: '', addEventListener: (type, fn) => { listeners[type] = fn; } };
const hidden = new Set(['d-none']);
const pending = {
    dataset: { stateField: fieldId },
    classList: {
        add: (name) => hidden.add(name),
        remove: (name) => hidden.delete(name),
        toggle: (name, on) => (on ? hidden.add(name) : hidden.delete(name)),
    },
};
global.onReady = (fn) => fn();
global.document = {
    querySelector: (selector) => ({ '#pending': pending, [`#${fieldId}`]: field })[selector] ?? null,
    getElementById: (id) => ({ pending, [fieldId]: field })[id] ?? null,
};

vm.runInThisContext(fs.readFileSync(path, 'utf8'), { filename: path });
assert.ok(hidden.has('d-none'), 'hidden while no state is chosen');
field.value = 'submitted';
listeners.change();
assert.ok(!hidden.has('d-none'), 'shown after a state is chosen');
field.value = '';
listeners.change();
assert.ok(hidden.has('d-none'), 'hidden again after the state is removed');
"""
    path = finders.find('orga/js/submission_filter.js')

    result = subprocess.run([node, '-e', script, path, state_field_id], capture_output=True, text=True, check=False)

    assert result.returncode == 0, result.stderr
