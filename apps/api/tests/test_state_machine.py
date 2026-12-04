"""Máquina de estados (contracts/state-machine.json) aplicada a Project: transições, papéis, efeitos."""

from __future__ import annotations

import pytest
from fakesecrets import GH_FAKE

from vibe_studio.db import session as dbs
from vibe_studio.db.models import Activity, Area, Project, Release
from vibe_studio.errors import ApiError
from vibe_studio.journey import machine as sm
from vibe_studio.journey.view import build_journey, compute_actions

ALL_ROLES = {"maker", "tech_reviewer", "business_approver", "admin"}


@pytest.fixture
def db(env, tmp_path):
    dbs.configure(f"sqlite:///{tmp_path / 'sm.db'}")
    s = dbs.new_session()
    yield s
    s.close()


@pytest.fixture
def proj(db) -> Project:
    a = Area(name="Fin", slug="fin", github_owner="acme", created_by="a@x.com")
    db.add(a)
    db.flush()
    p = Project(area_id=a.id, name="P", slug="p1", app_name_dev="p1-dev", app_name_staging="p1-stg",
                app_name_prod="p1", state="creating_repo", created_by="maker@x.com", stage_completed_at={})
    db.add(p)
    db.flush()
    return p


def go(db, p, event, roles=ALL_ROLES):
    by = sm.get_machine().transition(p.state, event)
    assert by is not None, f"{p.state} não aceita {event}"
    return sm.fire(db, p, event, actor="u@x.com", roles=roles if by.by == "user" else None)


def test_spec_loaded_matches_contract():
    m = sm.get_machine()
    assert m.initial_state == "creating_repo"
    assert len(m.states) == 13
    assert [s["id"] for s in m.stages] == ["start", "build", "tech_review", "business_review", "live"]
    assert set(sm.EVENT_ACTION) <= m.events
    # todo evento by=user tem ação mapeada (checagem de papel)
    spec = m.spec
    for t in spec["transitions"]:
        if t["by"] == "user":
            assert t["event"] in sm.EVENT_ACTION, t


@pytest.mark.parametrize("t", sm.get_machine.__wrapped__().spec["transitions"],
                         ids=lambda t: f"{t['from']}--{t['event']}")
def test_every_transition_applies(db, proj, t):
    proj.state = t["from"]
    if t["to"] == "@origin":
        proj.state_before_publish = t["originStates"][-1]
    fired = sm.fire(db, proj, t["event"], actor="x", roles=ALL_ROLES if t["by"] == "user" else None)
    expected = t["originStates"][-1] if t["to"] == "@origin" else t["to"]
    assert proj.state == expected == fired.to_state


def test_happy_path_two_cycles(db, proj):
    go(db, proj, "repo_ready")
    assert proj.state == "building"
    assert proj.current_release_number == 1
    db.add(Release(project_id=proj.id, number=1, feature_branch="feature/v1", release_branch="release/v1"))
    for ev in ["publish_requested", "publish_succeeded", "review_changes_requested", "publish_requested",
               "publish_succeeded", "feature_pr_merged", "staging_deployed", "business_approved",
               "release_pr_merged", "prod_deployed"]:
        go(db, proj, ev)
    assert proj.state == "live"
    assert proj.live_version_number == 1
    assert proj.current_release_number == 2  # start_next_cycle
    rel = db.query(Release).filter_by(project_id=proj.id, number=1).one()
    assert rel.state == "live" and rel.live_at is not None
    j = build_journey(db, proj, ALL_ROLES, "u@x.com")
    assert [s["status"] for s in j["stages"]] == ["done"] * 5
    assert all(s["completedAt"] for s in j["stages"])
    # ciclo 2: mantém a etapa 1 concluída, reabre 2..5
    go(db, proj, "change_started")
    j = build_journey(db, proj, ALL_ROLES, "u@x.com")
    assert proj.state == "building"
    assert [s["status"] for s in j["stages"]] == ["done", "current", "upcoming", "upcoming", "upcoming"]
    assert j["stages"][0]["completedAt"] and j["stages"][4]["completedAt"] is None
    assert j["releaseNumber"] == 2 and j["liveVersionNumber"] == 1
    kinds = [a.kind for a in db.query(Activity).filter_by(project_id=proj.id).order_by(Activity.id)]
    assert kinds[0] == "project_ready" and "prod_deployed" in kinds and kinds[-1] == "change_started"


def test_business_rejection_abandons_release_and_starts_next_cycle(db, proj):
    proj.state = "in_business_review"
    db.add(Release(project_id=proj.id, number=1, feature_branch="feature/v1", release_branch="release/v1",
                   state="in_staging"))
    db.flush()
    go(db, proj, "business_rejected")
    assert proj.state == "building"
    assert proj.current_release_number == 2
    assert db.query(Release).filter_by(number=1).one().state == "abandoned"


@pytest.mark.parametrize("origin", ["building", "changes_requested", "in_tech_review", "staging_failed"])
def test_publish_failed_returns_to_origin(db, proj, origin):
    proj.state = origin
    go(db, proj, "publish_requested")
    assert proj.state == "publishing" and proj.state_before_publish == origin
    go(db, proj, "publish_failed")
    assert proj.state == origin
    assert proj.state_before_publish is None


def test_publish_failed_with_unknown_origin_falls_back_to_building(db, proj):
    proj.state, proj.state_before_publish = "publishing", "live"
    go(db, proj, "publish_failed")
    assert proj.state == "building"


def test_invalid_transition_is_409_with_business_text(db, proj):
    proj.state = "building"
    with pytest.raises(ApiError) as e:
        sm.fire(db, proj, "business_approved", actor="x", roles=ALL_ROLES)
    assert e.value.status == 409 and e.value.code == "invalid_transition"
    assert "Aprovar e publicar" in e.value.detail and "Construa o seu app" in e.value.detail


@pytest.mark.parametrize("state,event,roles,ok", [
    ("building", "publish_requested", {"maker"}, True),
    ("building", "publish_requested", {"business_approver"}, False),
    ("building", "publish_requested", {"tech_reviewer"}, False),
    ("in_business_review", "business_approved", {"business_approver"}, True),
    ("in_business_review", "business_approved", {"maker"}, False),
    ("in_business_review", "business_rejected", {"admin"}, True),
    ("setup_failed", "retry_setup", {"maker"}, True),
    ("setup_failed", "retry_setup", {"tech_reviewer"}, False),
    ("prod_failed", "retry_promotion", {"business_approver"}, True),
    ("prod_failed", "retry_promotion", {"maker"}, False),
])
def test_user_events_check_roles(db, proj, state, event, roles, ok):
    proj.state = state
    if ok:
        sm.fire(db, proj, event, actor="x", roles=roles)
    else:
        with pytest.raises(ApiError) as e:
            sm.fire(db, proj, event, actor="x", roles=roles)
        assert e.value.status == 403 and e.value.code == "forbidden_role"
        assert proj.state == state


def test_user_event_without_roles_is_forbidden(db, proj):
    proj.state = "building"
    with pytest.raises(ApiError) as e:
        sm.fire(db, proj, "publish_requested", actor="x", roles=None)
    assert e.value.status == 403


def test_try_fire_is_idempotent_for_syncer(db, proj):
    proj.state = "in_tech_review"
    assert sm.try_fire(db, proj, "feature_pr_merged", actor="github") is not None
    assert proj.state == "deploying_staging"
    assert sm.try_fire(db, proj, "feature_pr_merged", actor="github") is None  # repetido: ignorado
    assert proj.state == "deploying_staging"


def test_error_states_show_error_stage_and_last_error(db, proj):
    proj.state = "deploying_staging"
    go(db, proj, "staging_deploy_failed")
    sm.set_error(proj, "Falha no deploy", f"token {GH_FAKE} vazou")
    j = build_journey(db, proj, {"maker"}, "m@x.com")
    assert j["currentStage"] == 4
    assert [s["status"] for s in j["stages"]] == ["done", "done", "done", "error", "upcoming"]
    assert j["lastError"]["title"] == "Falha no deploy"
    assert "ghp_" not in j["lastError"]["detail"]  # C6
    go(db, proj, "publish_requested", roles={"maker"})
    assert proj.last_error is None


def test_journey_actions_by_role_and_busy_state(db, proj):
    proj.state, proj.draft_version_id = "building", "v1"
    acts = {a.id: a for a in compute_actions(db, proj, {"business_approver"}, "b@x.com")}
    assert not acts["publish"].enabled and "quem constrói" in acts["publish"].disabled_reason
    assert acts["sync"].enabled
    proj.active_turn_id = "t1"
    acts = {a.id: a for a in compute_actions(db, proj, {"maker"}, "m@x.com")}
    assert not acts["send_message"].enabled and "assistente" in acts["send_message"].disabled_reason
    assert not acts["publish"].enabled


def test_segregation_of_duties_disables_approve_for_publishers(db, proj):
    proj.state = "in_business_review"
    db.add(Release(project_id=proj.id, number=1, feature_branch="feature/v1", release_branch="release/v1",
                   publishers=["m@x.com", "m2@x.com"]))
    db.flush()
    for who in ("m@x.com", "m2@x.com"):  # qualquer commit da release, não só o último
        a = {x.id: x for x in compute_actions(db, proj, {"business_approver"}, who)}
        assert not a["approve"].enabled and "não pode aprová-la" in a["approve"].disabled_reason
        assert a["reject"].enabled
    a = {x.id: x for x in compute_actions(db, proj, {"admin"}, "m@x.com")}
    assert not a["approve"].enabled and "justificativa" in a["approve"].disabled_reason
    a = {x.id: x for x in compute_actions(db, proj, {"business_approver"}, "outro@x.com")}
    assert a["approve"].enabled
