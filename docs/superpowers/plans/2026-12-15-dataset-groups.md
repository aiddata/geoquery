# Dataset Groups (GEO-52) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers-extended-cc:subagent-driven-development (recommended) or superpowers-extended-cc:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show a family of closely related raster datasets (first: WorldPop population by age and sex) as one entry in the GeoQuery request UI, with one checkbox card per dimension, while every member stays an ordinary `Dataset`.

**Architecture:** A group ingest JSON (`"type": "dataset_group"`) is expanded by the ingest code into ordinary member datasets, each carrying `other.group`. The API adds a `group` field to dataset summaries and a `/api/datasets/groups/<name>/` endpoint that returns the members' shared measures and periods. The frontend folds members into one list row, offers a `GroupOptions` panel, and writes one ordinary raster cart item per ticked member, tagged with its group so Review can collapse them into one line.

**Tech Stack:** Django + DRF (backend, `uv run`), SvelteKit 5 runes + TypeScript (frontend), `bun test` for frontend unit tests, Django `TestCase`/`SimpleTestCase` for backend tests.

**Spec:** `docs/superpowers/specs/2026-12-15-dataset-groups-design.md`

**User decisions (already made):**
- "One entry, extra dimension" — a group is one list entry with extra dimension cards.
- "Column per member and year" — one output column per member × measure × period; no combined sums.
- UI-only grouping: members stay ordinary datasets (task creation, reuse, results, MCP, STAC, docs unchanged).
- Dimension picker "A": one checkbox list per dimension, selection is the cross product; no grid, no presets.
- "A for both": one row per group in the dataset list; one summary line per group on Review.
- "i'd be tempted to do a single "group" JSON for these types" → one group ingest JSON per group, expanded by ingest.
- WorldPop: "Both, as two groups" (Global1 2000–2020 and R2025A 2015–2030) — handled in a separate geo-datasets plan, not this one.
- No commits, pushes or deploys without explicit user approval (CLAUDE.md). The commit steps below are prepared commands; run them only once the user approves.

---

## Notes that refine the spec

These come from reading the code while planning. They don't change any user decision.

1. **Periods are matched by label, not resource name.** `DatasetResource.name` is `f"{dataset.name}_{date_str}"` (`backend/datasets/ingest.py`), so it differs between members. The group endpoint matches periods by `label` (the date string, or `"none"` for a temporally invariant member). Each member in the response carries `resource_names: {label: resource name}` so the frontend can build ordinary cart items.
2. **Summary `group` also carries `order`** (the dimension value order), so the list can order members without fetching the group.
3. **`CartItem.group` also carries `size`** (members in the group) so Review can print "(6 of 40)" without fetching.
4. **No component-test tooling exists** (no testing-library or DOM environment in `frontend/package.json`). Completeness and column count are pure functions in `utils/datasetGroups.ts`, unit-tested there; `GroupOptions.svelte` only calls them. `bun run check` type-checks the components.
5. **Group endpoint reuses `DatasetDetailSerializer`** for one member's shared metadata, so the response has the `DatasetDetail` shape (minus `id`) and `RasterOptions` and `DatasetMetadata` can render it unchanged.

## File structure

Backend (`backend/`):
- Modify `datasets/ingest.py` — `DatasetGroupError`, `is_dataset_group`, `expand_dataset_group` (pure: validate + merge), `ingest_dataset_group` (writes members, warns on missing ones).
- Modify `datasets/management/commands/ingest_dataset.py` — `_ingest_path` sends group JSONs to `ingest_dataset_group`.
- Modify `datasets/serializers.py` — `group` field on `DatasetSummarySerializer`.
- Modify `datasets/views.py` — `DatasetGroupView`.
- Modify `datasets/urls.py` — `groups/<str:name>/` before `<str:name>/`.
- Create `datasets/tests/test_groups.py` — ingest expansion, command dispatch, serializer field, endpoint.

Frontend (`frontend/src/lib/`):
- Modify `api.ts` — `DatasetGroupRef` on `DatasetSummary`, `DatasetGroupDetail`, `fetchDatasetGroup`.
- Create `utils/datasetGroups.ts` + `utils/datasetGroups.test.ts` — entries, search/category/coverage helpers, selection maths, cart-item building, Review rows and summary line.
- Modify `stores/cart.ts` + create `stores/cart.test.ts` — `group` on `CartItem`, `setGroupItems`, `tagGroups`.
- Modify `stores/datasetChoices.ts` — `groupSelection` for incomplete group ticks.
- Modify `components/datasets/DatasetSelector.svelte` — render entries.
- Modify `components/datasets/RasterOptions.svelte` — accept a group detail, an extra `splits` snippet and a `columnFactor`.
- Create `components/datasets/DimensionCard.svelte` — one checkbox card for one dimension.
- Create `components/datasets/GroupOptions.svelte` — the group's panel: fetch, header, options, cart sync.
- Modify `components/steps/CustomizeStep.svelte` — selecting a group, unfinished notice, Review's "Edit" link, tagging untagged member items.
- Modify `components/steps/ReviewStep.svelte` — one card per group.

## Commands

Backend tests need the Docker stack (sudo is passwordless; the stack is usually down):

```bash
cd /home/userx/work/geoquery/geoquery-update
sudo docker compose up -d
sudo docker compose exec -T backend echo ok        # probe; must print ok
sudo docker compose exec backend uv run python manage.py test datasets.tests.test_groups -v 2
```

Frontend:

```bash
cd /home/userx/work/geoquery/geoquery-update/frontend
bun test src/lib/utils/datasetGroups.test.ts
bun test src/lib/stores/cart.test.ts
sudo docker compose -f ../docker-compose.yml exec frontend bun run check
```

Work in a worktree: `git worktree add .worktrees/geo-52 -b geo-52` from the repo root (`.worktrees/` already exists and is ignored). Run all paths below relative to that worktree.

---

### Task 1: Group ingest expansion and validation

**Goal:** `ingest_dataset` command accepts a `"type": "dataset_group"` JSON, validates it, and ingests each member as an ordinary dataset with `other.group`, honouring `--update`, `--update-or-insert` and `--metadata-only`.

**Files:**
- Modify: `backend/datasets/ingest.py` (add after `ingest_dataset`, end of file)
- Modify: `backend/datasets/management/commands/ingest_dataset.py:116-130` (`_ingest_path`)
- Create: `backend/datasets/tests/test_groups.py`

**Acceptance Criteria:**
- [ ] `expand_dataset_group` returns one dict per member: `defaults` merged with member fields (member wins), `other` merged key by key, `other.group == {name, title, description, order, dimensions}`.
- [ ] A member without `title`/`short_name` gets `"<group title>: <v1>, <v2>"` / `"<v1>, <v2>"` (values in `order`'s dimension order).
- [ ] `DatasetGroupError` (a `ValueError`) is raised, listing every problem, for: missing `group.name`, missing `group.order`, no members, a member with no name, a duplicate member name, a member whose dimensions don't match `order`'s keys, a value not listed in `order`, two members with the same combination.
- [ ] `ingest_dataset_group` calls `ingest_dataset` (or `update_dataset_metadata` when `metadata_only=True`) once per member, inside one transaction, and logs a warning naming database datasets that carry this `group.name` but aren't in the file (they are not deleted).
- [ ] `call_command("ingest_dataset", <group json path>)` routes to `ingest_dataset_group`; a normal JSON still routes to `ingest_dataset`.

**Verify:** `sudo docker compose exec backend uv run python manage.py test datasets.tests.test_groups -v 2` → all `GroupExpansion*`, `GroupIngest*` and `GroupCommand*` tests pass.

**Steps:**

- [ ] **Step 1: Write the failing tests**

Create `backend/datasets/tests/test_groups.py`:

```python
"""Dataset groups (GEO-52): group ingest JSON, summary field, group endpoint."""

import json
import tempfile
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from datasets.ingest import DatasetGroupError, expand_dataset_group, ingest_dataset_group
from datasets.models import Dataset


def group_json(**overrides):
    data = {
        "type": "dataset_group",
        "group": {
            "name": "wp_test",
            "title": "WorldPop test",
            "description": "Population by age and sex",
            "order": {"Sex": ["Female", "Male"], "Age band": ["0–1", "1–4"]},
        },
        "defaults": {
            "type": "raster",
            "file_extension": ".tif",
            "license": "CC BY 4.0",
            "other": {"resolution": "0.0083", "version": "R2025A"},
        },
        "members": [
            {"name": f"wp_test_{s}_{a}", "path": f"/data/wp_test/{s}_{a}",
             "file_mask": "YYYY.tif", "dimensions": {"Sex": sex, "Age band": band}}
            for s, sex in (("f", "Female"), ("m", "Male"))
            for a, band in (("0", "0–1"), ("1", "1–4"))
        ],
    }
    data.update(overrides)
    return data


class GroupExpansionTests(SimpleTestCase):
    def test_defaults_are_merged_and_member_fields_win(self):
        data = group_json()
        data["members"][0]["license"] = "CC BY-NC 4.0"
        members = expand_dataset_group(data)
        self.assertEqual(len(members), 4)
        self.assertEqual(members[0]["license"], "CC BY-NC 4.0")
        self.assertEqual(members[1]["license"], "CC BY 4.0")
        self.assertEqual(members[1]["type"], "raster")
        self.assertNotIn("dimensions", members[0])

    def test_titles_and_short_names_are_generated_in_order(self):
        member = expand_dataset_group(group_json())[1]
        self.assertEqual(member["title"], "WorldPop test: Female, 1–4")
        self.assertEqual(member["short_name"], "Female, 1–4")

    def test_a_members_own_title_is_kept(self):
        data = group_json()
        data["members"][0]["title"] = "Girls under one"
        self.assertEqual(expand_dataset_group(data)[0]["title"], "Girls under one")

    def test_other_is_merged_and_carries_the_group(self):
        data = group_json()
        data["members"][2]["other"] = {"version": "R2025A-fix"}
        member = expand_dataset_group(data)[2]
        self.assertEqual(member["other"]["resolution"], "0.0083")
        self.assertEqual(member["other"]["version"], "R2025A-fix")
        self.assertEqual(
            member["other"]["group"],
            {
                "name": "wp_test",
                "title": "WorldPop test",
                "description": "Population by age and sex",
                "order": {"Sex": ["Female", "Male"], "Age band": ["0–1", "1–4"]},
                "dimensions": {"Sex": "Male", "Age band": "0–1"},
            },
        )

    def assertInvalid(self, data, *fragments):
        with self.assertRaises(DatasetGroupError) as ctx:
            expand_dataset_group(data)
        for fragment in fragments:
            self.assertIn(fragment, str(ctx.exception))

    def test_group_needs_a_name_an_order_and_members(self):
        self.assertInvalid({**group_json(), "group": {"order": {"Sex": ["Female"]}}}, "group.name")
        data = group_json()
        del data["group"]["order"]
        self.assertInvalid(data, "group.order")
        self.assertInvalid(group_json(members=[]), "no members")

    def test_member_name_problems(self):
        data = group_json()
        data["members"][1]["name"] = data["members"][0]["name"]
        del data["members"][2]["name"]
        self.assertInvalid(data, "wp_test_f_0: name used by another member", "member 2: no name")

    def test_dimension_problems_are_all_reported(self):
        data = group_json()
        data["members"][0]["dimensions"] = {"Sex": "Female"}
        data["members"][1]["dimensions"] = {"Sex": "Other", "Age band": "1–4"}
        data["members"][3]["dimensions"] = {"Sex": "Male", "Age band": "0–1"}
        self.assertInvalid(
            data,
            "wp_test_f_0: dimensions ['Sex'] do not match group.order ['Age band', 'Sex']",
            "wp_test_f_1: values not in group.order: Sex='Other'",
            "wp_test_m_1: same dimensions as wp_test_m_0",
        )


class GroupIngestTests(TestCase):
    def test_each_member_is_ingested_with_the_flags(self):
        with mock.patch("datasets.ingest.ingest_dataset") as ingest:
            ingest_dataset_group(group_json(), update_or_insert=True)
        self.assertEqual(ingest.call_count, 4)
        names = [c.args[0]["name"] for c in ingest.call_args_list]
        self.assertEqual(names, ["wp_test_f_0", "wp_test_f_1", "wp_test_m_0", "wp_test_m_1"])
        for c in ingest.call_args_list:
            self.assertEqual(c.kwargs, {"update": False, "update_or_insert": True})

    def test_metadata_only_updates_each_member(self):
        with mock.patch("datasets.ingest.update_dataset_metadata") as update, \
                mock.patch("datasets.ingest.ingest_dataset") as ingest:
            ingest_dataset_group(group_json(), metadata_only=True)
        self.assertEqual(update.call_count, 4)
        ingest.assert_not_called()
        self.assertEqual(update.call_args_list[0].args[0]["other"]["group"]["name"], "wp_test")

    def test_invalid_group_writes_nothing(self):
        data = group_json()
        data["members"][1]["dimensions"] = {"Sex": "Female", "Age band": "0–1"}
        with mock.patch("datasets.ingest.ingest_dataset") as ingest:
            with self.assertRaises(DatasetGroupError):
                ingest_dataset_group(data)
        ingest.assert_not_called()

    def test_members_missing_from_the_file_are_warned_about_not_deleted(self):
        Dataset.objects.create(name="wp_test_x_9", path="/d/x9", other={"group": {"name": "wp_test"}})
        Dataset.objects.create(name="unrelated", path="/d/u", other={"group": {"name": "other"}})
        with mock.patch("datasets.ingest.ingest_dataset"), \
                mock.patch("datasets.ingest.logger") as logger:
            ingest_dataset_group(group_json())
        warnings = " ".join(str(c.args[0]) for c in logger.warning.call_args_list)
        self.assertIn("wp_test_x_9", warnings)
        self.assertNotIn("unrelated", warnings)
        self.assertTrue(Dataset.objects.filter(name="wp_test_x_9").exists())


class GroupCommandTests(SimpleTestCase):
    def write(self, tmp, data):
        path = Path(tmp) / "ingest.json"
        path.write_text(json.dumps(data))
        return str(path)

    def test_group_json_goes_to_the_group_ingest(self):
        cmd = "datasets.management.commands.ingest_dataset"
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch(f"{cmd}.ingest_dataset_group") as group, \
                mock.patch(f"{cmd}.ingest_dataset") as single, \
                mock.patch(f"{cmd}.Command.run_post_ingest_hooks", create=True):
            call_command("ingest_dataset", self.write(tmp, group_json()), metadata_only=True, skip_checks=True)
        group.assert_called_once()
        self.assertEqual(group.call_args.kwargs["metadata_only"], True)
        single.assert_not_called()

    def test_plain_json_still_goes_to_the_dataset_ingest(self):
        cmd = "datasets.management.commands.ingest_dataset"
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch(f"{cmd}.ingest_dataset_group") as group, \
                mock.patch(f"{cmd}.ingest_dataset") as single, \
                mock.patch(f"{cmd}.Command.run_post_ingest_hooks", create=True):
            call_command("ingest_dataset", self.write(tmp, {"name": "ds", "path": "/d/ds"}), skip_checks=True)
        single.assert_called_once()
        group.assert_not_called()
```

Before running, open `backend/analytics/management/commands/base.py` and find the name of the post-ingest hook method that `BaseIngestCommand` runs after `handle` (it honours `self.skip_post_ingest_hooks`). Replace `run_post_ingest_hooks` in both `GroupCommandTests` patches with that real method name, and drop `create=True`. If the command tests then need a database, change `GroupCommandTests` to `TestCase`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `sudo docker compose exec backend uv run python manage.py test datasets.tests.test_groups -v 2`
Expected: ImportError — `cannot import name 'DatasetGroupError' from 'datasets.ingest'`.

- [ ] **Step 3: Implement expansion and group ingest**

Append to `backend/datasets/ingest.py`:

```python
# ── Dataset groups (GEO-52) ─────────────────────────────────────────────
#
# A group ingest JSON describes a family of datasets that the request UI
# shows as one entry with extra dimensions (e.g. WorldPop by sex and age
# band). Each member is ingested as an ordinary dataset; other.group is the
# database copy of the group, rewritten on every ingest of the group JSON.


class DatasetGroupError(ValueError):
    """A group ingest JSON that cannot be expanded."""


def is_dataset_group(data: dict) -> bool:
    return isinstance(data, dict) and data.get("type") == "dataset_group"


def expand_dataset_group(data: dict) -> list[dict]:
    """Validate a group ingest JSON and return one ingest dict per member.

    Raises DatasetGroupError listing every problem found, before anything is
    written.
    """
    group = data.get("group") or {}
    name = group.get("name")
    order = group.get("order") or {}
    members = data.get("members") or []
    defaults = data.get("defaults") or {}

    if not name:
        raise DatasetGroupError("Group JSON has no group.name")
    if not order:
        raise DatasetGroupError(f"Group {name!r} has no group.order")
    if not members:
        raise DatasetGroupError(f"Group {name!r} has no members")

    errors = []
    seen_names = set()
    seen_combos = {}
    for i, member in enumerate(members):
        label = member.get("name") or f"member {i}"
        if not member.get("name"):
            errors.append(f"{label}: no name")
        elif member["name"] in seen_names:
            errors.append(f"{label}: name used by another member")
        else:
            seen_names.add(member["name"])

        dims = member.get("dimensions") or {}
        if set(dims) != set(order):
            errors.append(
                f"{label}: dimensions {sorted(dims)} do not match group.order {sorted(order)}"
            )
            continue
        bad = [f"{d}={v!r}" for d, v in dims.items() if v not in order[d]]
        if bad:
            errors.append(f"{label}: values not in group.order: {', '.join(bad)}")
            continue
        combo = tuple(dims[d] for d in order)
        if combo in seen_combos:
            errors.append(f"{label}: same dimensions as {seen_combos[combo]}")
        else:
            seen_combos[combo] = label

    if errors:
        raise DatasetGroupError(
            f"Group {name!r} is invalid:\n  " + "\n  ".join(errors)
        )

    group_meta = {k: group.get(k) for k in ("name", "title", "description", "order")}
    group_title = group.get("title") or name
    expanded = []
    for member in members:
        values = [member["dimensions"][d] for d in order]
        merged = {**defaults, **{k: v for k, v in member.items() if k != "dimensions"}}
        merged.setdefault("title", f"{group_title}: {', '.join(values)}")
        merged.setdefault("short_name", ", ".join(values))
        merged["other"] = {
            **(defaults.get("other") or {}),
            **(member.get("other") or {}),
            "group": {**group_meta, "dimensions": dict(member["dimensions"])},
        }
        expanded.append(merged)
    return expanded


def ingest_dataset_group(
    json_data: dict | Path,
    update: bool = False,
    update_or_insert: bool = False,
    metadata_only: bool = False,
) -> list[Dataset]:
    """Ingest every member of a group ingest JSON as an ordinary dataset."""
    data = _load_json(json_data)
    members = expand_dataset_group(data)
    name = data["group"]["name"]

    with transaction.atomic():
        if metadata_only:
            datasets = [update_dataset_metadata(m) for m in members]
        else:
            datasets = [
                ingest_dataset(m, update=update, update_or_insert=update_or_insert)
                for m in members
            ]

    listed = {m["name"] for m in members}
    missing = sorted(
        Dataset.objects.filter(other__group__name=name)
        .exclude(name__in=listed)
        .values_list("name", flat=True)
    )
    if missing:
        logger.warning(
            f"Group {name!r}: datasets in the database but not in the group JSON "
            f"(left as they are): {', '.join(missing)}"
        )
    logger.success(f"Finished group ingest for {name!r}: {len(datasets)} member(s)")
    return datasets
```

- [ ] **Step 4: Route group JSONs in the command**

In `backend/datasets/management/commands/ingest_dataset.py`, change the import line to:

```python
from datasets.ingest import (
    ingest_dataset,
    ingest_dataset_group,
    is_dataset_group,
    update_dataset_metadata,
)
```

and add this at the top of `_ingest_path`, before the `if options["metadata_only"]:` branch:

```python
        if is_dataset_group(json.loads(json_path.read_text())):
            self.stdout.write(f"Ingesting dataset group from {json_path}")
            ingest_dataset_group(
                json_data=json_path,
                update=options["update"],
                update_or_insert=options["update_or_insert"],
                metadata_only=options["metadata_only"],
            )
            self.stdout.write(self.style.SUCCESS("Dataset group ingest complete."))
            return
```

(`json` is already imported in that module.)

- [ ] **Step 5: Run tests to verify they pass**

Run: `sudo docker compose exec backend uv run python manage.py test datasets.tests.test_groups datasets.tests.test_ingest -v 2`
Expected: all pass, including the existing `test_ingest` suite.

- [ ] **Step 6: Commit (only after the user approves)**

```bash
git add backend/datasets/ingest.py backend/datasets/management/commands/ingest_dataset.py backend/datasets/tests/test_groups.py
git commit -m "Ingest dataset groups as ordinary member datasets (GEO-52)"
```

---

### Task 2: Group field on dataset summaries

**Goal:** `/api/datasets/` and `/api/datasets/coverage/` give each dataset a `group` field: `{name, title, order, dimensions}` from `other.group`, or `null`.

**Files:**
- Modify: `backend/datasets/serializers.py:14-44` (`DatasetSummarySerializer`)
- Test: `backend/datasets/tests/test_groups.py`

**Acceptance Criteria:**
- [ ] A dataset whose `other.group.name` is set serializes `group == {"name", "title", "order", "dimensions"}` from `other.group`.
- [ ] A dataset with `other` null, `{}`, or a `group` lacking `name` serializes `group: null`.
- [ ] `GET /api/datasets/` includes the field.

**Verify:** `sudo docker compose exec backend uv run python manage.py test datasets.tests.test_groups.SummaryGroupFieldTests -v 2` → 3 tests pass.

**Steps:**

- [ ] **Step 1: Write the failing tests**

Append to `backend/datasets/tests/test_groups.py`:

```python
from datasets.serializers import DatasetSummarySerializer
from geoquery.testing import ReplicaReadsTestMixin

GROUP = {
    "name": "wp_test",
    "title": "WorldPop test",
    "description": "Population by age and sex",
    "order": {"Sex": ["Female", "Male"]},
    "dimensions": {"Sex": "Female"},
}


class SummaryGroupFieldTests(ReplicaReadsTestMixin, TestCase):
    def test_group_comes_from_other(self):
        ds = Dataset.objects.create(name="a", path="/d/a", other={"group": GROUP, "version": "x"})
        self.assertEqual(
            DatasetSummarySerializer(ds).data["group"],
            {"name": "wp_test", "title": "WorldPop test",
             "order": {"Sex": ["Female", "Male"]}, "dimensions": {"Sex": "Female"}},
        )

    def test_no_group_is_null(self):
        for i, other in enumerate([None, {}, {"group": {"title": "no name"}}, {"group": "bad"}]):
            ds = Dataset.objects.create(name=f"n{i}", path=f"/d/n{i}", other=other)
            self.assertIsNone(DatasetSummarySerializer(ds).data["group"], other)

    def test_list_endpoint_includes_it(self):
        Dataset.objects.create(name="a", path="/d/a", active=True, public=True, other={"group": GROUP})
        rows = self.client.get("/api/datasets/").json()
        self.assertEqual(rows[0]["group"]["name"], "wp_test")
```

- [ ] **Step 2: Run to verify failure**

Run: `sudo docker compose exec backend uv run python manage.py test datasets.tests.test_groups.SummaryGroupFieldTests -v 2`
Expected: FAIL with `KeyError: 'group'`.

- [ ] **Step 3: Implement**

In `backend/datasets/serializers.py`, add a module-level helper above `DatasetSummarySerializer`:

```python
def group_of(obj) -> dict | None:
    """The dataset's group (GEO-52) from other.group, or None."""
    group = obj.other.get("group") if isinstance(obj.other, dict) else None
    if not isinstance(group, dict) or not group.get("name"):
        return None
    return group
```

In `DatasetSummarySerializer`, add the field and method, and `"group"` to `Meta.fields` after `"bbox"`:

```python
    group = serializers.SerializerMethodField()

    def get_group(self, obj):
        group = group_of(obj)
        if group is None:
            return None
        return {
            "name": group["name"],
            "title": group.get("title"),
            "order": group.get("order") or {},
            "dimensions": group.get("dimensions") or {},
        }
```

- [ ] **Step 4: Run to verify pass**

Run: `sudo docker compose exec backend uv run python manage.py test datasets.tests.test_groups datasets.tests.test_serializers -v 2`
Expected: PASS.

- [ ] **Step 5: Commit (only after the user approves)**

```bash
git add backend/datasets/serializers.py backend/datasets/tests/test_groups.py
git commit -m "Add group to dataset summaries (GEO-52)"
```

---

### Task 3: Group endpoint

**Goal:** `GET /api/datasets/groups/<name>/` returns the group's metadata, the measures and periods every visible member shares, and the visible members, or 404 when none is visible.

**Files:**
- Modify: `backend/datasets/views.py` (new `DatasetGroupView` after `DatasetDetailView`)
- Modify: `backend/datasets/urls.py:6-9`
- Test: `backend/datasets/tests/test_groups.py`

**Acceptance Criteria:**
- [ ] Response has `name`, `title`, `description`, `order` from the group, and the first visible member's shared metadata (`type`, `processing_class`, `source_name`, `citation`, `license`, `temporal_*`, `details`, `resolution`, `version`, …) with no `id`, `filters` or `outcomes`.
- [ ] `extract_types` holds only measures every visible member has (filtered by user access, as the detail view does).
- [ ] `resources` holds only periods every visible member has, matched by `label` (`"none"` for a temporally invariant resource), each with `name` set to that label.
- [ ] `members` lists visible members, ordered by name, as `{name, title, dimensions, resource_names: {label: resource name}}`.
- [ ] Hidden (non-public) members are left out; a group with no visible member returns 404.
- [ ] `/api/datasets/groups/x/` doesn't collide with a dataset named `groups`.

**Verify:** `sudo docker compose exec backend uv run python manage.py test datasets.tests.test_groups.GroupEndpointTests -v 2` → all pass.

**Steps:**

- [ ] **Step 1: Write the failing tests**

Append to `backend/datasets/tests/test_groups.py`:

```python
from datetime import datetime, timezone

from datasets.models import DatasetResource, ProcessingOption


class GroupEndpointTests(ReplicaReadsTestMixin, TestCase):
    def member(self, name, sex, years, measures, public=True):
        ds = Dataset.objects.create(
            name=name, path=f"/d/{name}", active=True, public=public, type="raster",
            title=f"WorldPop test: {sex}", citation="WorldPop (2025)", temporal_type="year",
            other={"group": {**GROUP, "dimensions": {"Sex": sex}}, "resolution": "0.0083"},
        )
        for y in years:
            DatasetResource.objects.create(
                dataset=ds, name=f"{name}_{y}", label=str(y), path=f"/d/{name}/{y}.tif",
                temporal=datetime(y, 1, 1, tzinfo=timezone.utc),
            )
        for m in measures:
            ProcessingOption.objects.create(
                dataset=ds, short_name=m, function="zonal_stats", active=True, public=True
            )
        return ds

    def get(self, name="wp_test", status=200):
        response = self.client.get(f"/api/datasets/groups/{name}/")
        self.assertEqual(response.status_code, status)
        return response.json()

    def test_shared_measures_and_periods_only(self):
        self.member("wp_f", "Female", [2015, 2020, 2025], ["sum", "mean"])
        self.member("wp_m", "Male", [2015, 2020], ["sum"])
        data = self.get()
        self.assertEqual(data["name"], "wp_test")
        self.assertEqual(data["title"], "WorldPop test")
        self.assertEqual(data["order"], {"Sex": ["Female", "Male"]})
        self.assertEqual([t["short_name"] for t in data["extract_types"]], ["sum"])
        self.assertEqual([r["name"] for r in data["resources"]], ["2015", "2020"])
        self.assertEqual(data["citation"], "WorldPop (2025)")
        self.assertEqual(data["resolution"], 0.0083)
        for key in ("id", "filters", "outcomes"):
            self.assertNotIn(key, data)

    def test_members_carry_dimensions_and_resource_names(self):
        self.member("wp_f", "Female", [2015], ["sum"])
        self.member("wp_m", "Male", [2015], ["sum"])
        self.assertEqual(
            self.get()["members"],
            [
                {"name": "wp_f", "title": "WorldPop test: Female", "dimensions": {"Sex": "Female"},
                 "resource_names": {"2015": "wp_f_2015"}},
                {"name": "wp_m", "title": "WorldPop test: Male", "dimensions": {"Sex": "Male"},
                 "resource_names": {"2015": "wp_m_2015"}},
            ],
        )

    def test_hidden_members_are_left_out(self):
        self.member("wp_f", "Female", [2015], ["sum"])
        self.member("wp_m", "Male", [2015, 2020], ["sum"], public=False)
        data = self.get()
        self.assertEqual([m["name"] for m in data["members"]], ["wp_f"])

    def test_404_when_no_member_is_visible(self):
        self.member("wp_m", "Male", [2015], ["sum"], public=False)
        self.get(status=404)
        self.get("nope", status=404)
```

Check the `DatasetResource` and `ProcessingOption` required fields in `backend/datasets/models.py` before running, and add any other non-null field the `create` calls need.

- [ ] **Step 2: Run to verify failure**

Run: `sudo docker compose exec backend uv run python manage.py test datasets.tests.test_groups.GroupEndpointTests -v 2`
Expected: FAIL — 404 for every request (the URL falls through to `DatasetDetailView` with name `groups`).

- [ ] **Step 3: Implement the view**

In `backend/datasets/views.py`, import `DatasetDetailSerializer` and `group_of` from `.serializers` if not already imported, plus `from django.http import Http404` and `from rest_framework.views import APIView` / `from rest_framework.response import Response` if missing. Add after `DatasetDetailView`:

```python
class DatasetGroupView(APIView):
    """One dataset group (GEO-52): its members' shared options.

    Members are ordinary datasets carrying other.group. Only members visible
    to the caller count; the measures and periods offered are those every one
    of them has, so a selection can never ask a member for something it
    lacks. Periods are matched by label, since resource names include the
    dataset name.
    """

    # Detail fields that belong to one dataset, not the group
    _MEMBER_ONLY = ("id", "name", "title", "description", "resources",
                    "extract_types", "filters", "outcomes")

    def get(self, request, name):
        members = list(
            _replica_datasets(request.user)
            .filter(other__group__name=name)
            .prefetch_related("resources", "processing_options")
            .order_by("name")
        )
        if not members:
            raise Http404

        details = [
            DatasetDetailSerializer(m, context={"request": request}).data for m in members
        ]

        def period(resource):
            return resource["label"] or "none"

        shared_types = set.intersection(
            *({t["short_name"] for t in d["extract_types"]} for d in details)
        )
        shared_periods = set.intersection(
            *({period(r) for r in d["resources"]} for d in details)
        )

        base = details[0]
        group = group_of(members[0])
        data = {k: v for k, v in base.items() if k not in self._MEMBER_ONLY}
        data.update(
            name=group["name"],
            title=group.get("title"),
            description=group.get("description"),
            order=group.get("order") or {},
            extract_types=[t for t in base["extract_types"] if t["short_name"] in shared_types],
            resources=[
                {**r, "id": None, "name": period(r)}
                for r in base["resources"]
                if period(r) in shared_periods
            ],
            members=[
                {
                    "name": d["name"],
                    "title": d["title"],
                    "dimensions": group_of(m).get("dimensions") or {},
                    "resource_names": {period(r): r["name"] for r in d["resources"]},
                }
                for m, d in zip(members, details)
            ],
        )
        return Response(data)
```

- [ ] **Step 4: Add the URL**

In `backend/datasets/urls.py`, add before the `<str:name>/` line:

```python
    path("groups/<str:name>/", views.DatasetGroupView.as_view(), name="dataset-group"),
```

- [ ] **Step 5: Run to verify pass**

Run: `sudo docker compose exec backend uv run python manage.py test datasets -v 2`
Expected: all `datasets` tests pass.

- [ ] **Step 6: Commit (only after the user approves)**

```bash
git add backend/datasets/views.py backend/datasets/urls.py backend/datasets/tests/test_groups.py
git commit -m "Add dataset group endpoint (GEO-52)"
```

---

### Task 4: Frontend API types and group helpers

**Goal:** `api.ts` knows the group shapes and can fetch a group, and a pure `utils/datasetGroups.ts` does all group logic (list entries, matching, coverage, selection maths, cart items, Review rows and summary line), fully unit-tested.

**Files:**
- Modify: `frontend/src/lib/api.ts` (after `DatasetSummary`, ~line 258; after `fetchDatasetDetail`, ~line 370)
- Modify: `frontend/src/lib/stores/cart.ts:17-31` (only the `CartItem` interface: add `group?`)
- Create: `frontend/src/lib/utils/datasetGroups.ts`
- Create: `frontend/src/lib/utils/datasetGroups.test.ts`

**Acceptance Criteria:**
- [ ] `buildEntries` keeps ungrouped datasets as `{kind: 'dataset'}`, folds members into one `{kind: 'group'}` at the first member's position, members ordered by `order`.
- [ ] `entryMatchesSearch` matches the group title, any member's title or tag, or a tag of a matching category; `entryInCategory` matches if any member has a wanted tag.
- [ ] `entryCoverage` returns the member with the fewest covered boundary sets' list (undefined when no member reports it).
- [ ] `selectedMembers`, `groupComplete`, `groupColumns` follow the spec's rules (≥1 measure, ≥1 value per dimension, ≥1 period when the group has periods; columns = members × measures × max(1, periods)).
- [ ] `groupCartItems` builds one raster item per selected member, with member resource names, labels, an existing item's custom name kept, and `group: {name, title, size, dimensions}`.
- [ ] `selectionFromItems` rebuilds ticks (dimension values in `order`, measures, period labels) from a group's member items, or returns null when none are in the cart.
- [ ] `reviewRows` collapses items with the same `group.name` into one row at the first item's position; `groupSummaryLine` produces e.g. `Female, Male × 0–1 (2 of 4) · 2015, 2020 · sum → 4 columns`.

**Verify:** `cd frontend && bun test src/lib/utils/datasetGroups.test.ts` → all tests pass.

**Steps:**

- [ ] **Step 1: Add the API types and fetch**

In `frontend/src/lib/api.ts`, add above `export interface DatasetSummary`:

```ts
/** A dataset's group (GEO-52): members of a group are listed as one entry. */
export interface DatasetGroupRef {
	name: string;
	title: string | null;
	/** Each dimension's values, in display order */
	order: Record<string, string[]>;
	/** This member's value for each dimension */
	dimensions: Record<string, string>;
}
```

Add to `DatasetSummary`, after `covered_boundary_sets?`:

```ts
	/** Set when the dataset is a member of a dataset group (GEO-52) */
	group?: DatasetGroupRef | null;
```

Add after `fetchDatasetDetail`:

```ts
export interface DatasetGroupMember {
	name: string;
	title: string | null;
	dimensions: Record<string, string>;
	/** Period label (as in DatasetGroupDetail.resources[].name) → this member's resource name */
	resource_names: Record<string, string>;
}

/**
 * A dataset group (GEO-52): the shared metadata of one member, the measures
 * and periods every visible member has, and the members. Shaped like
 * DatasetDetail (without id) so the raster options and metadata panels can
 * show it; resources[].name is the period label, not a resource name.
 */
export interface DatasetGroupDetail extends Omit<DatasetDetail, 'id'> {
	order: Record<string, string[]>;
	members: DatasetGroupMember[];
}

export async function fetchDatasetGroup(name: string): Promise<DatasetGroupDetail> {
	const response = await fetch(`/api/datasets/groups/${encodeURIComponent(name)}/`);
	if (!response.ok) {
		throw new Error(`Failed to fetch dataset group: ${response.status}`);
	}
	return response.json();
}
```

In `frontend/src/lib/stores/cart.ts`, add to `CartItem` after `kwargs?`:

```ts
	/**
	 * A member of a dataset group (GEO-52): an ordinary raster entry, tagged so
	 * Customize and Review can treat the group's entries as one.
	 */
	group?: { name: string; title: string; size: number; dimensions: Record<string, string> };
```

- [ ] **Step 2: Write the failing tests**

Create `frontend/src/lib/utils/datasetGroups.test.ts`:

```ts
import { describe, expect, test } from 'bun:test';
import type { DatasetGroupDetail, DatasetSummary } from '#lib/api.js';
import type { CartItem } from '#lib/stores/cart.js';
import {
	buildEntries,
	emptyGroupSelection,
	entryCoverage,
	entryInCategory,
	entryKey,
	entryMatchesSearch,
	groupCartItems,
	groupColumns,
	groupComplete,
	groupKey,
	groupSummaryLine,
	reviewRows,
	selectedMembers,
	selectionFromItems
} from './datasetGroups';

const ORDER = { Sex: ['Female', 'Male'], 'Age band': ['0–1', '1–4'] };

function summary(name: string, extra: Partial<DatasetSummary> = {}): DatasetSummary {
	return {
		id: 1, name, title: name.toUpperCase(), description: null, type: 'raster',
		processing_class: 'zonal_stats', tags: [], source_name: null, source_url: null,
		license: null, license_url: null, citation: null, temporal_name: null,
		temporal_type: null, temporal_start: null, temporal_end: null,
		date_updated: '2026-01-01', bbox: null, ...extra
	};
}

const member = (name: string, sex: string, band: string, extra: Partial<DatasetSummary> = {}) =>
	summary(name, { group: { name: 'wp', title: 'WorldPop', order: ORDER, dimensions: { Sex: sex, 'Age band': band } }, ...extra });

function detail(): DatasetGroupDetail {
	const m = (name: string, sex: string, band: string) => ({
		name, title: `WorldPop: ${sex}, ${band}`, dimensions: { Sex: sex, 'Age band': band },
		resource_names: { '2015': `${name}_2015`, '2020': `${name}_2020` }
	});
	return {
		name: 'wp', title: 'WorldPop', description: null, type: 'raster', processing_class: 'zonal_stats',
		temporal_name: 'Datetime', temporal_type: 'year', order: ORDER,
		extract_types: [{ short_name: 'sum', description: '' }, { short_name: 'mean', description: '' }],
		resources: [
			{ id: null, name: '2015', label: '2015', path: '', temporal: '2015-01-01' },
			{ id: null, name: '2020', label: '2020', path: '', temporal: '2020-01-01' }
		],
		members: [m('wp_f0', 'Female', '0–1'), m('wp_f1', 'Female', '1–4'), m('wp_m0', 'Male', '0–1'), m('wp_m1', 'Male', '1–4')]
	} as unknown as DatasetGroupDetail;
}

describe('buildEntries', () => {
	test('folds members into one entry at the first member, ordered by order', () => {
		const entries = buildEntries([
			summary('a'), member('wp_m1', 'Male', '1–4'), summary('b'), member('wp_f0', 'Female', '0–1'), member('wp_f1', 'Female', '1–4')
		]);
		expect(entries.map(entryKey)).toEqual(['a', groupKey('wp'), 'b']);
		const group = entries[1];
		expect(group.kind).toBe('group');
		if (group.kind === 'group') {
			expect(group.members.map((m) => m.name)).toEqual(['wp_f0', 'wp_f1', 'wp_m1']);
			expect(group.group.title).toBe('WorldPop');
		}
	});
});

describe('matching', () => {
	const [group] = buildEntries([member('wp_f0', 'Female', '0–1', { tags: ['Population'] }), member('wp_m0', 'Male', '0–1')]);
	test('search matches the group title, a member title or tag, or a category tag', () => {
		expect(entryMatchesSearch(group, 'worldpop', new Set())).toBe(true);
		expect(entryMatchesSearch(group, 'wp_m0', new Set())).toBe(true);
		expect(entryMatchesSearch(group, 'popul', new Set())).toBe(true);
		expect(entryMatchesSearch(group, 'demog', new Set(['population']))).toBe(true);
		expect(entryMatchesSearch(group, 'rain', new Set())).toBe(false);
	});
	test('a category matches when any member has a wanted tag', () => {
		expect(entryInCategory(group, new Set(['population']))).toBe(true);
		expect(entryInCategory(group, new Set(['climate']))).toBe(false);
	});
});

describe('entryCoverage', () => {
	test('is the least-covered member', () => {
		const [group] = buildEntries([
			member('wp_f0', 'Female', '0–1', { covered_boundary_sets: [1, 2] }),
			member('wp_m0', 'Male', '0–1', { covered_boundary_sets: [1] })
		]);
		expect(entryCoverage(group)).toEqual([1]);
		const [plain] = buildEntries([summary('a')]);
		expect(entryCoverage(plain)).toBeUndefined();
	});
});

describe('selection', () => {
	const d = detail();
	test('selected members are the cross product of the ticks', () => {
		const sel = { extractTypes: ['sum'], resources: ['2015'], dimensions: { Sex: ['Male', 'Female'], 'Age band': ['0–1'] } };
		expect(selectedMembers(d, sel).map((m) => m.name)).toEqual(['wp_f0', 'wp_m0']);
		expect(groupColumns(d, sel)).toBe(2);
	});
	test('complete needs a measure, a value per dimension and a period', () => {
		const sel = emptyGroupSelection(d.order);
		expect(sel).toEqual({ extractTypes: [], resources: [], dimensions: { Sex: [], 'Age band': [] } });
		expect(groupComplete(d, { ...sel, extractTypes: ['sum'], resources: ['2015'], dimensions: { Sex: ['Male'], 'Age band': [] } })).toBe(false);
		expect(groupComplete(d, { extractTypes: ['sum'], resources: [], dimensions: { Sex: ['Male'], 'Age band': ['0–1'] } })).toBe(false);
		expect(groupComplete(d, { extractTypes: ['sum'], resources: ['2015'], dimensions: { Sex: ['Male'], 'Age band': ['0–1'] } })).toBe(true);
	});
	test('a group without periods needs none', () => {
		const invariant = { ...d, temporal_name: 'Temporally Invariant', resources: [] };
		expect(groupComplete(invariant, { extractTypes: ['sum'], resources: [], dimensions: { Sex: ['Male'], 'Age band': ['0–1'] } })).toBe(true);
	});
});

describe('cart items', () => {
	const d = detail();
	const sel = { extractTypes: ['sum'], resources: ['2020', '2015'], dimensions: { Sex: ['Female'], 'Age band': ['0–1', '1–4'] } };
	test('one raster item per selected member, with its resource names', () => {
		const items = groupCartItems(d, sel, [{ customName: 'Girls', datasetName: 'wp_f0' } as CartItem]);
		expect(items.map((i) => i.datasetName)).toEqual(['wp_f0', 'wp_f1']);
		expect(items[0]).toEqual({
			customName: 'Girls', datasetName: 'wp_f0', datasetTitle: 'WorldPop: Female, 0–1', datasetType: 'raster',
			processingClass: 'zonal_stats', extractTypes: ['sum'], resources: ['wp_f0_2015', 'wp_f0_2020'],
			resourceLabels: ['2015', '2020'],
			group: { name: 'wp', title: 'WorldPop', size: 4, dimensions: { Sex: 'Female', 'Age band': '0–1' } }
		});
		expect(items[1].customName).toBe('WorldPop: Female, 1–4');
	});
	test('ticks rebuild from the items', () => {
		const items = groupCartItems(d, sel, []);
		const other = { customName: 'x', datasetName: 'other', datasetTitle: 'x', datasetType: 'raster', processingClass: 'zonal_stats', extractTypes: ['max'] };
		expect(selectionFromItems(d, [other, ...items])).toEqual({
			extractTypes: ['sum'], resources: ['2015', '2020'], dimensions: { Sex: ['Female'], 'Age band': ['0–1', '1–4'] }
		});
		expect(selectionFromItems(d, [other])).toBeNull();
	});
});

describe('review', () => {
	const d = detail();
	const items = groupCartItems(d, { extractTypes: ['sum'], resources: ['2015', '2020'], dimensions: { Sex: ['Female', 'Male'], 'Age band': ['0–1'] } }, []);
	const plain = { customName: 'a', datasetName: 'a', datasetTitle: 'A', datasetType: 'raster', processingClass: 'zonal_stats' };
	test('group items collapse into one row at the first item', () => {
		const rows = reviewRows([plain, items[0], plain, items[1]]);
		expect(rows.map((r) => r.kind)).toEqual(['item', 'group', 'item']);
		const g = rows[1];
		if (g.kind === 'group') {
			expect(g.indices).toEqual([1, 3]);
			expect(g.group.name).toBe('wp');
		}
	});
	test('summary line', () => {
		expect(groupSummaryLine(items, ORDER)).toBe('Female, Male × 0–1 (2 of 4) · 2015, 2020 · sum → 4 columns');
	});
});
```

- [ ] **Step 3: Run to verify failure**

Run: `cd frontend && bun test src/lib/utils/datasetGroups.test.ts`
Expected: FAIL — `Cannot find module './datasetGroups'`.

- [ ] **Step 4: Implement**

Create `frontend/src/lib/utils/datasetGroups.ts`:

```ts
/**
 * Dataset groups (GEO-52): a family of datasets shown as one entry with
 * extra dimensions (e.g. WorldPop by sex and age band). Members stay
 * ordinary datasets; everything here is presentation and cart bookkeeping.
 */
import type { DatasetGroupDetail, DatasetGroupMember, DatasetSummary } from '#lib/api.js';
import type { CartItem } from '#lib/stores/cart.js';
import { entryColumns } from './outputColumns.js';

export interface GroupInfo {
	name: string;
	title: string;
	order: Record<string, string[]>;
}

export type DatasetEntry =
	| { kind: 'dataset'; dataset: DatasetSummary }
	| { kind: 'group'; group: GroupInfo; members: DatasetSummary[] };

export type GroupEntry = Extract<DatasetEntry, { kind: 'group' }>;

/** Key for a group wherever dataset names are used as keys (choices, links). */
const GROUP_PREFIX = 'group:';
export const groupKey = (name: string) => `${GROUP_PREFIX}${name}`;
export const groupNameFromKey = (key: string): string | null =>
	key.startsWith(GROUP_PREFIX) ? key.slice(GROUP_PREFIX.length) : null;

/** A member's position in the group's order, dimension by dimension. */
function rank(order: Record<string, string[]>, dims: Record<string, string>): number[] {
	return Object.entries(order).map(([d, values]) => values.indexOf(dims[d] ?? ''));
}

function compareRanks(a: number[], b: number[]): number {
	for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return a[i] - b[i];
	return 0;
}

/** The list's entries: datasets as they are, each group's members folded into one entry. */
export function buildEntries(datasets: DatasetSummary[]): DatasetEntry[] {
	const entries: DatasetEntry[] = [];
	const groups = new Map<string, GroupEntry>();
	for (const dataset of datasets) {
		const g = dataset.group;
		if (!g) {
			entries.push({ kind: 'dataset', dataset });
			continue;
		}
		let entry = groups.get(g.name);
		if (!entry) {
			entry = { kind: 'group', group: { name: g.name, title: g.title ?? g.name, order: g.order ?? {} }, members: [] };
			groups.set(g.name, entry);
			entries.push(entry);
		}
		entry.members.push(dataset);
	}
	for (const entry of groups.values()) {
		const order = entry.group.order;
		entry.members.sort((a, b) => compareRanks(rank(order, a.group!.dimensions), rank(order, b.group!.dimensions)));
	}
	return entries;
}

export const entryKey = (e: DatasetEntry) => (e.kind === 'dataset' ? e.dataset.name : groupKey(e.group.name));
export const entryTitle = (e: DatasetEntry) => (e.kind === 'dataset' ? (e.dataset.title ?? e.dataset.name) : e.group.title);
export const entryDatasets = (e: DatasetEntry) => (e.kind === 'dataset' ? [e.dataset] : e.members);

/** Search: the entry's title, any member's title or tag, or a tag of a category whose name matched. */
export function entryMatchesSearch(e: DatasetEntry, q: string, categoryTags: Set<string>): boolean {
	if (entryTitle(e).toLowerCase().includes(q)) return true;
	return entryDatasets(e).some(
		(d) =>
			(d.title ?? d.name).toLowerCase().includes(q) ||
			d.name.toLowerCase().includes(q) ||
			d.tags?.some((t) => t.toLowerCase().includes(q) || categoryTags.has(t.toLowerCase()))
	);
}

export function entryInCategory(e: DatasetEntry, wanted: Set<string>): boolean {
	return entryDatasets(e).some((d) => d.tags?.some((t) => wanted.has(t.toLowerCase())));
}

/** The boundary sets the entry covers: for a group, its least-covered member's. */
export function entryCoverage(e: DatasetEntry): number[] | undefined {
	let least: number[] | undefined;
	for (const d of entryDatasets(e)) {
		const c = d.covered_boundary_sets;
		if (c && (!least || c.length < least.length)) least = c;
	}
	return least;
}

export const entryDateUpdated = (e: DatasetEntry) =>
	entryDatasets(e).reduce((latest, d) => ((d.date_updated ?? '') > latest ? d.date_updated : latest), '');

// ── Selection ──────────────────────────────────────────────────

export interface GroupSelection {
	extractTypes: string[];
	/** Period labels (DatasetGroupDetail.resources[].name) */
	resources: string[];
	/** Ticked values per dimension */
	dimensions: Record<string, string[]>;
}

export function emptyGroupSelection(order: Record<string, string[]>): GroupSelection {
	return { extractTypes: [], resources: [], dimensions: Object.fromEntries(Object.keys(order).map((d) => [d, []])) };
}

type GroupShape = Pick<DatasetGroupDetail, 'order' | 'members' | 'resources' | 'temporal_name'>;

export const groupHasPeriods = (d: Pick<DatasetGroupDetail, 'resources' | 'temporal_name'>) =>
	d.temporal_name !== 'Temporally Invariant' && d.resources.length > 0;

/** The members in the cross product of the ticked dimension values, in the group's order. */
export function selectedMembers(d: GroupShape, sel: GroupSelection): DatasetGroupMember[] {
	return d.members
		.filter((m) => Object.keys(d.order).every((dim) => sel.dimensions[dim]?.includes(m.dimensions[dim])))
		.sort((a, b) => compareRanks(rank(d.order, a.dimensions), rank(d.order, b.dimensions)));
}

export function groupComplete(d: GroupShape, sel: GroupSelection): boolean {
	return (
		sel.extractTypes.length > 0 &&
		Object.keys(d.order).every((dim) => (sel.dimensions[dim]?.length ?? 0) > 0) &&
		(!groupHasPeriods(d) || sel.resources.length > 0)
	);
}

/** Columns per feature: members × measures × periods. */
export function groupColumns(d: GroupShape, sel: GroupSelection): number {
	return selectedMembers(d, sel).length * sel.extractTypes.length * Math.max(1, sel.resources.length);
}

/** Anything ticked at all (to tell an untouched group from an unfinished one). */
export const groupStarted = (sel: GroupSelection) =>
	sel.extractTypes.length > 0 || sel.resources.length > 0 || Object.values(sel.dimensions).some((v) => v.length > 0);

/**
 * One ordinary raster cart item per selected member, with that member's
 * resource names. Periods are kept in the group's order; a name the user gave
 * an existing item is kept.
 */
export function groupCartItems(d: DatasetGroupDetail, sel: GroupSelection, existing: CartItem[]): CartItem[] {
	const periods = d.resources.filter((r) => sel.resources.includes(r.name));
	return selectedMembers(d, sel).map((m) => {
		const title = m.title ?? m.name;
		const kept = periods.filter((p) => m.resource_names[p.name]);
		return {
			customName: existing.find((i) => i.datasetName === m.name)?.customName ?? title,
			datasetName: m.name,
			datasetTitle: title,
			datasetType: d.type,
			processingClass: d.processing_class,
			extractTypes: d.extract_types.map((t) => t.short_name).filter((t) => sel.extractTypes.includes(t)),
			resources: kept.map((p) => m.resource_names[p.name]),
			resourceLabels: kept.map((p) => p.label ?? p.name),
			group: { name: d.name, title: d.title ?? d.name, size: d.members.length, dimensions: { ...m.dimensions } }
		};
	});
}

/** The ticks a group's cart items stand for, or null when none of its members is in the cart. */
export function selectionFromItems(d: DatasetGroupDetail, items: CartItem[]): GroupSelection | null {
	const byName = new Map(d.members.map((m) => [m.name, m]));
	const mine = items.filter((i) => i.kwargs == null && byName.has(i.datasetName));
	if (mine.length === 0) return null;
	const dims = Object.fromEntries(
		Object.entries(d.order).map(([dim, values]) => [
			dim,
			values.filter((v) => mine.some((i) => byName.get(i.datasetName)!.dimensions[dim] === v))
		])
	);
	const measures = new Set(mine.flatMap((i) => i.extractTypes ?? []));
	const labels = new Set<string>();
	for (const i of mine) {
		const m = byName.get(i.datasetName)!;
		for (const [label, resource] of Object.entries(m.resource_names)) {
			if (i.resources?.includes(resource)) labels.add(label);
		}
	}
	return {
		extractTypes: d.extract_types.map((t) => t.short_name).filter((t) => measures.has(t)),
		resources: d.resources.map((r) => r.name).filter((r) => labels.has(r)),
		dimensions: dims
	};
}

// ── Review ─────────────────────────────────────────────────────

export type ReviewRow =
	| { kind: 'item'; item: CartItem; index: number }
	| { kind: 'group'; group: NonNullable<CartItem['group']>; items: CartItem[]; indices: number[] };

/** The cart as Review lists it: a group's items as one row, where its first item is. */
export function reviewRows(items: CartItem[]): ReviewRow[] {
	const rows: ReviewRow[] = [];
	const groups = new Map<string, Extract<ReviewRow, { kind: 'group' }>>();
	items.forEach((item, index) => {
		if (!item.group) {
			rows.push({ kind: 'item', item, index });
			return;
		}
		let row = groups.get(item.group.name);
		if (!row) {
			row = { kind: 'group', group: item.group, items: [], indices: [] };
			groups.set(item.group.name, row);
			rows.push(row);
		}
		row.items.push(item);
		row.indices.push(index);
	});
	return rows;
}

/** "Female, Male × 0–1 (2 of 4) · 2015, 2020 · sum → 4 columns" */
export function groupSummaryLine(items: CartItem[], order: Record<string, string[]>): string {
	if (items.length === 0) return '';
	const dims = Object.entries(order)
		.map(([dim, values]) => values.filter((v) => items.some((i) => i.group?.dimensions[dim] === v)).join(', '))
		.join(' × ');
	const size = items[0].group?.size ?? items.length;
	const periods = [...new Set(items.flatMap((i) => i.resourceLabels ?? []))].sort();
	const measures = [...new Set(items.flatMap((i) => i.extractTypes ?? []))];
	const columns = items.reduce((n, i) => n + entryColumns(i), 0);
	const parts = [`${dims} (${items.length} of ${size})`];
	if (periods.length) parts.push(periods.join(', '));
	parts.push(`${measures.join(', ')} → ${columns.toLocaleString()} column${columns === 1 ? '' : 's'}`);
	return parts.join(' · ');
}
```

`groupSummaryLine` takes `order` because `CartItem.group` doesn't carry it; Review gets `order` from the group entry (Task 8).

- [ ] **Step 5: Run to verify pass**

Run: `cd frontend && bun test src/lib/utils/datasetGroups.test.ts`
Expected: PASS. If `DatasetResource.id` is typed `number`, the `id: null` in the test fixture is covered by the `as unknown as` cast; leave the API type as it is.

- [ ] **Step 6: Commit (only after the user approves)**

```bash
git add frontend/src/lib/api.ts frontend/src/lib/stores/cart.ts frontend/src/lib/utils/datasetGroups.ts frontend/src/lib/utils/datasetGroups.test.ts
git commit -m "Add dataset group types and helpers (GEO-52)"
```

---

### Task 5: Cart and choices support for groups

**Goal:** The cart can replace all of a group's items at once and tag untagged member items, and incomplete group ticks can be kept in `datasetChoices`.

**Files:**
- Modify: `frontend/src/lib/stores/cart.ts` (inside `createCartStore`, after `removeRasterItem`)
- Modify: `frontend/src/lib/stores/datasetChoices.ts:16-37` (`DatasetChoices`)
- Create: `frontend/src/lib/stores/cart.test.ts`

**Acceptance Criteria:**
- [ ] `cart.setGroupItems(name, items)` removes every item whose `group.name === name` (or whose `datasetName` is one of `items`' and has no kwargs), and inserts `items` at the first removed item's position (end when there was none); `setGroupItems(name, [])` removes the group.
- [ ] `cart.tagGroups(tags)` sets `group` on raster items (no kwargs) whose `datasetName` is in the map and that have no `group`; other items are untouched.
- [ ] `DatasetChoices` has optional `groupSelection: GroupSelection`.

**Verify:** `cd frontend && bun test src/lib/stores/cart.test.ts` → all pass.

**Steps:**

- [ ] **Step 1: Write the failing tests**

Create `frontend/src/lib/stores/cart.test.ts`:

```ts
import { beforeEach, describe, expect, test } from 'bun:test';
import { get } from 'svelte/store';
import { cart, type CartItem } from './cart';

const G = (dims: Record<string, string>) => ({ name: 'wp', title: 'WorldPop', size: 4, dimensions: dims });
const item = (datasetName: string, extra: Partial<CartItem> = {}): CartItem => ({
	customName: datasetName, datasetName, datasetTitle: datasetName, datasetType: 'raster',
	processingClass: 'zonal_stats', extractTypes: ['sum'], ...extra
});

beforeEach(() => cart.clear());

describe('setGroupItems', () => {
	test('replaces the group in place', () => {
		cart.setItems([item('a'), item('wp_f0', { group: G({ Sex: 'Female' }) }), item('b'), item('wp_m0', { group: G({ Sex: 'Male' }) })]);
		cart.setGroupItems('wp', [item('wp_m0', { group: G({ Sex: 'Male' }) }), item('wp_m1', { group: G({ Sex: 'Male' }) })]);
		expect(get(cart).map((i) => i.datasetName)).toEqual(['a', 'wp_m0', 'wp_m1', 'b']);
	});
	test('replaces an untagged copy of a member too', () => {
		cart.setItems([item('wp_f0')]);
		cart.setGroupItems('wp', [item('wp_f0', { group: G({ Sex: 'Female' }) })]);
		expect(get(cart)).toHaveLength(1);
		expect(get(cart)[0].group?.name).toBe('wp');
	});
	test('appends a new group and removes an emptied one', () => {
		cart.setItems([item('a')]);
		cart.setGroupItems('wp', [item('wp_f0', { group: G({ Sex: 'Female' }) })]);
		expect(get(cart).map((i) => i.datasetName)).toEqual(['a', 'wp_f0']);
		cart.setGroupItems('wp', []);
		expect(get(cart).map((i) => i.datasetName)).toEqual(['a']);
	});
});

describe('tagGroups', () => {
	test('tags untagged raster members only', () => {
		const featureItem = item('wp_f0', { kwargs: { outcome: 'count' } });
		cart.setItems([item('wp_f0'), featureItem, item('a')]);
		cart.tagGroups(new Map([['wp_f0', G({ Sex: 'Female' })]]));
		const [raster, feature, other] = get(cart);
		expect(raster.group?.name).toBe('wp');
		expect(feature.group).toBeUndefined();
		expect(other.group).toBeUndefined();
	});
});
```

Check `cart.setItems` and `cart.clear` exist in `cart.ts` (both are used elsewhere: `cart.setItems` in `CustomizeStep.svelte`, `cart.clear` in `ReviewStep.svelte`).

- [ ] **Step 2: Run to verify failure**

Run: `cd frontend && bun test src/lib/stores/cart.test.ts`
Expected: FAIL — `cart.setGroupItems is not a function`.

- [ ] **Step 3: Implement**

In `frontend/src/lib/stores/cart.ts`, inside `createCartStore`'s returned object, after `removeRasterItem`:

```ts
		/**
		 * Put a dataset group's entries in the cart (GEO-52), replacing all of
		 * its current ones (and any untagged raster entry for one of its
		 * members) where the first of them was. An empty list removes the group.
		 */
		setGroupItems(groupName: string, next: CartItem[]) {
			update((items) => {
				const names = new Set(next.map((i) => i.datasetName));
				const isMine = (i: CartItem) =>
					i.group?.name === groupName || (i.kwargs == null && !i.group && names.has(i.datasetName));
				const at = items.findIndex(isMine);
				const rest = items.filter((i) => !isMine(i));
				if (at === -1) return [...rest, ...next];
				const before = items.slice(0, at).filter((i) => !isMine(i)).length;
				return [...rest.slice(0, before), ...next, ...rest.slice(before)];
			});
		},
		/**
		 * Tag raster entries for group members that lack their group, as entries
		 * rebuilt from a saved request or share link do.
		 */
		tagGroups(tags: Map<string, NonNullable<CartItem['group']>>) {
			update((items) => {
				if (!items.some((i) => i.kwargs == null && !i.group && tags.has(i.datasetName))) return items;
				return items.map((i) =>
					i.kwargs == null && !i.group && tags.has(i.datasetName) ? { ...i, group: tags.get(i.datasetName) } : i
				);
			});
		},
```

In `frontend/src/lib/stores/datasetChoices.ts`, add `import type { GroupSelection } from '#lib/utils/datasetGroups.js';` and to `DatasetChoices`:

```ts
	/**
	 * A dataset group's ticks while they aren't complete (GEO-52), stored
	 * under groupKey(name). Complete, the group's cart entries hold them.
	 */
	groupSelection?: GroupSelection;
```

- [ ] **Step 4: Run to verify pass**

Run: `cd frontend && bun test src/lib/stores/cart.test.ts src/lib/utils/datasetGroups.test.ts`
Expected: PASS.

- [ ] **Step 5: Commit (only after the user approves)**

```bash
git add frontend/src/lib/stores/cart.ts frontend/src/lib/stores/cart.test.ts frontend/src/lib/stores/datasetChoices.ts
git commit -m "Cart support for dataset groups (GEO-52)"
```

---

### Task 6: One row per group in the dataset list

**Goal:** `DatasetSelector` lists entries: ordinary datasets as before, and one row per group showing its title, "N datasets", the column count and unsaved mark totalled across members, and a coverage chip from its least-covered member.

**Files:**
- Modify: `frontend/src/lib/components/datasets/DatasetSelector.svelte`

**Acceptance Criteria:**
- [ ] New optional props `selectedGroupName?: string | null` and `onSelectGroup?: (entry: GroupEntry) => void`; existing props unchanged.
- [ ] Filtering, search and sorting run over `buildEntries(datasets)` using `entryInCategory`, `entryMatchesSearch`, `entryTitle`, `entryCoverage` and `entryDateUpdated`.
- [ ] A group row shows the group title, "N datasets", its total columns (sum of `columnCounts` over members) and the unsaved mark when `unsavedNames` has `groupKey(name)` or any member name; clicking it calls `onSelectGroup`; `aria-pressed` reflects `selectedGroupName`.
- [ ] The count line reads "X of Y datasets" over entries.
- [ ] `bun run check` reports no new errors.

**Verify:** `sudo docker compose exec frontend bun run check` → 0 errors in `DatasetSelector.svelte`; manual check in Task 9.

**Steps:**

- [ ] **Step 1: Script changes**

In the `<script>`, add imports:

```ts
	import {
		buildEntries,
		entryCoverage,
		entryDatasets,
		entryDateUpdated,
		entryInCategory,
		entryKey,
		entryMatchesSearch,
		entryTitle,
		groupKey,
		type DatasetEntry,
		type GroupEntry
	} from '#lib/utils/datasetGroups.js';
```

Add to `Props` and the destructuring:

```ts
		/** The open dataset group, if any (GEO-52) */
		selectedGroupName?: string | null;
		onSelectGroup?: (entry: GroupEntry) => void;
```

```ts
		selectedGroupName = null,
		onSelectGroup = () => {},
```

Replace `coveredCount`, `isPartial` and `anyPartial` with entry versions:

```ts
	const entries = $derived(buildEntries(datasets));

	/** How many of the selected boundary sets an entry covers (all, when not reported). */
	function coveredCount(e: DatasetEntry): number {
		return entryCoverage(e)?.length ?? boundarySets.length;
	}
	const isPartial = (e: DatasetEntry) => {
		const covered = entryCoverage(e);
		return boundarySets.length > 1 && !!covered && covered.length < boundarySets.length;
	};
	const anyPartial = $derived(entries.some(isPartial));
	const entryColumns = (e: DatasetEntry) =>
		entryDatasets(e).reduce((n, d) => n + (columnCounts.get(d.name) ?? 0), 0);
	const entryUnsaved = (e: DatasetEntry) =>
		e.kind === 'dataset'
			? unsavedNames.has(e.dataset.name)
			: unsavedNames.has(groupKey(e.group.name)) || e.members.some((m) => unsavedNames.has(m.name));
	const isSelected = (e: DatasetEntry) =>
		e.kind === 'dataset' ? selectedDataset?.name === e.dataset.name : selectedGroupName === e.group.name;
```

Replace `filteredDatasets` with:

```ts
	let filteredEntries = $derived.by(() => {
		let result = entries;

		// Filter by category: any of the category's tags (settings.DATASET_CATEGORIES);
		// a group matches when any member does
		if (selectedCategory !== 'all') {
			const wanted = new Set(categories.find((c) => c.tag === selectedCategory)?.tags ?? []);
			result = result.filter((e) => entryInCategory(e, wanted));
		}

		// Filter by search text: a title or tag, or the name of a category it's in
		// (GEO-154); a group matches on its title or any member's
		if (searchText.trim()) {
			const q = searchText.trim().toLowerCase();
			const categoryTags = new Set(
				categories.filter((c) => c.display.toLowerCase().includes(q)).flatMap((c) => c.tags)
			);
			result = result.filter((e) => entryMatchesSearch(e, q, categoryTags));
		}

		// Sort; ties in coverage or date fall back to name, A to Z
		const byName = (a: DatasetEntry, b: DatasetEntry) => entryTitle(a).localeCompare(entryTitle(b));
		result = [...result].sort((a, b) => {
			let cmp: number;
			if (activeSort === 'date_updated') {
				cmp = entryDateUpdated(a).localeCompare(entryDateUpdated(b));
			} else if (activeSort === 'coverage') {
				cmp = coveredCount(a) - coveredCount(b);
			} else {
				return activeAsc ? byName(a, b) : byName(b, a);
			}
			return (activeAsc ? cmp : -cmp) || byName(a, b);
		});

		return result;
	});
```

- [ ] **Step 2: Markup changes**

Change the count line to `{filteredEntries.length} of {entries.length} datasets`.

Replace the list body (`{#if filteredDatasets.length === 0} … {/if}` inside `<div class="space-y-1 p-2">`) with:

```svelte
			{#if filteredEntries.length === 0}
				<p class="px-4 py-8 text-center text-sm text-muted-foreground">No datasets found.</p>
			{:else}
				{#each filteredEntries as entry (entryKey(entry))}
					{@const partial = isPartial(entry)}
					{@const cols = entryColumns(entry)}
					{@const outOfRange = entry.kind === 'dataset' && outOfRangeNames.has(entry.dataset.name)}
					<!-- The whole row selects; the selected dataset's metadata is in
					     the centre panel. The coverage chip sits over the row's top
					     right, outside the button, so it can have its own tooltip. -->
					<div class="relative">
					<button
						type="button"
						class="block w-full cursor-pointer rounded-md px-3 py-2.5 text-left transition-colors
							{isSelected(entry) ? 'bg-primary/10 text-primary' : 'hover:bg-muted'}"
						aria-pressed={isSelected(entry)}
						onclick={() => (entry.kind === 'dataset' ? onSelect(entry.dataset) : onSelectGroup(entry))}
					>
						<p class="flex items-start gap-2 text-sm font-bold leading-snug {partial ? 'pr-6' : ''}">
							<span class="min-w-0 flex-1">{entryTitle(entry)}</span>
							{#if entryUnsaved(entry)}
								<CircleAlert class="mt-0.5 size-4 shrink-0 text-warning-text" aria-hidden="true" />
								<span class="sr-only">(a selection not complete yet)</span>
							{/if}
							{#if partial}
								<span class="sr-only">(covers {coveredCount(entry)} of {boundarySets.length} selected boundary sets)</span>
							{/if}
						</p>
						<!-- A group says how many datasets it holds; any entry shows an
						     out-of-range flag or what it adds to the output -->
						{#if entry.kind === 'group' || outOfRange || cols}
						<div class="mt-px flex items-center gap-1.5">
							{#if entry.kind === 'group'}
								<span class="text-xs text-muted-foreground">{entry.members.length} datasets</span>
							{/if}
							{#if outOfRange}
								<Badge variant="warning">out of range</Badge>
							{/if}
							{#if cols}
								<span class="ml-auto text-xs tabular-nums text-muted-foreground">
									{cols.toLocaleString()} column{cols === 1 ? '' : 's'}<span class="sr-only">{' '}in your request</span>
								</span>
							{/if}
						</div>
						{/if}
					</button>
					{#if partial}
						<div class="absolute right-2 top-2">
							<CoverageChip sets={boundarySets} covered={entryCoverage(entry) ?? []} />
						</div>
					{/if}
					</div>
				{/each}
			{/if}
```

- [ ] **Step 3: Type-check**

Run: `sudo docker compose exec frontend bun run check`
Expected: no errors in `DatasetSelector.svelte` (CustomizeStep doesn't pass the new props yet; they're optional).

- [ ] **Step 4: Commit (only after the user approves)**

```bash
git add frontend/src/lib/components/datasets/DatasetSelector.svelte
git commit -m "List each dataset group as one row (GEO-52)"
```

---

### Task 7: Group options panel and Customize wiring

**Goal:** Selecting a group on Customize opens `GroupOptions`: the group's title, description and shared metadata, the Measure card, and under "Split results by" one checkbox card per dimension plus Time Periods; ticks write one raster cart item per selected member as soon as the selection is complete, keep incomplete ticks in `datasetChoices`, and rebuild from the cart when the group is reopened.

**Files:**
- Modify: `frontend/src/lib/components/datasets/RasterOptions.svelte`
- Create: `frontend/src/lib/components/datasets/DimensionCard.svelte`
- Create: `frontend/src/lib/components/datasets/GroupOptions.svelte`
- Modify: `frontend/src/lib/components/steps/CustomizeStep.svelte`

**Acceptance Criteria:**
- [ ] `RasterOptions` accepts a `DatasetGroupDetail` as `dataset` (type `RasterOptionsSource`), an optional `splits` snippet rendered first in the "Split results by" section (the section shows when the dataset has periods or `splits` is given), and `columnFactor` (default 1) multiplying its column note. A plain dataset renders exactly as before.
- [ ] `DimensionCard` shows the dimension name, `(n/total)`, an "All <dimension>" toggle and one checkbox per value in order; shift-click selects a range.
- [ ] `GroupOptions` fetches `fetchDatasetGroup(name)`, starts from `selectionFromItems(detail, $cart)` else `datasetChoices.get(groupKey(name))?.groupSelection` else `emptyGroupSelection`.
- [ ] Each change: complete → `cart.setGroupItems(name, groupCartItems(...))` and `datasetChoices.clear(groupKey(name))`; incomplete → `cart.setGroupItems(name, [])` and, if `groupStarted`, `datasetChoices.save(groupKey(name), {groupSelection})`, else clear.
- [ ] A status line says "In your request: N columns per feature" when complete, or lists what is missing (a measure / a <dimension> value / a time period); missing cards are marked only after something is ticked. A Reset button clears the ticks.
- [ ] `CustomizeStep` passes `selectedGroupName`/`onSelectGroup` to the selector, shows `GroupOptions` when a group is open, opens a group from Review's link (`page.state.dataset === groupKey(name)`), counts `groupSelection` choices as unfinished (with the group title in the notice), and tags untagged member items with `cart.tagGroups` after datasets load.
- [ ] `bun run check` reports no errors.

**Verify:** `sudo docker compose exec frontend bun run check` → 0 errors; then the manual check in Task 9.

**Steps:**

- [ ] **Step 1: Generalise RasterOptions**

In `RasterOptions.svelte`:

```ts
	import type { Snippet } from 'svelte';
	import type { DatasetDetail, DatasetGroupDetail, ExtractType } from '#lib/api.js';

	/** What the options need: a dataset, or a dataset group's shared options (GEO-52) */
	type RasterOptionsSource = DatasetDetail | DatasetGroupDetail;
```

Change `Props`:

```ts
	interface Props {
		dataset: RasterOptionsSource;
		options: RasterSelection;
		onOptionsChange: (options: RasterSelection) => void;
		/** Required cards with nothing chosen, to mark (GEO-163) */
		missing?: { measure: boolean; periods: boolean };
		/** More cards for "Split results by", before Time Periods (a group's dimensions) */
		splits?: Snippet;
		/** Multiplies the column note: a group's selected members */
		columnFactor?: number;
	}

	let { dataset, options, onOptionsChange, missing = { measure: false, periods: false }, splits, columnFactor = 1 }: Props = $props();
```

Change `periodColumns` to `options.extractTypes.length * Math.max(1, options.resources.length) * columnFactor` only when `splits` is set, keeping today's value otherwise:

```ts
	const periodColumns = $derived(
		splits
			? options.extractTypes.length * Math.max(1, options.resources.length) * columnFactor
			: options.extractTypes.length * options.resources.length
	);
```

Change the type of the `periodLabel` parameter to `RasterOptionsSource['resources'][number]`.

Replace the `{#if isTemporallyVarying} <OptionsSection …> <Card.Root …Time Periods…> </OptionsSection> {/if}` block's outer structure so the section renders for `splits` too and lays cards side by side:

```svelte
	{#if isTemporallyVarying || splits}
		<OptionsSection
			id="periods"
			title="Split results by"
			summary={SPLIT_SUMMARY}
			help={SPLIT_HELP}
			note="{periodColumns} column{periodColumns === 1 ? '' : 's'} per feature"
		>
			<div class="flex flex-wrap items-start gap-3">
				{@render splits?.()}
				{#if isTemporallyVarying}
					<!-- the existing Time Periods <Card.Root> … </Card.Root>, unchanged -->
				{/if}
			</div>
		</OptionsSection>
	{/if}
```

(Move the existing Time Periods `Card.Root` element, unchanged, into the inner `{#if isTemporallyVarying}`.)

- [ ] **Step 2: Create DimensionCard**

Create `frontend/src/lib/components/datasets/DimensionCard.svelte`:

```svelte
<script lang="ts">
	import * as Card from '#lib/components/ui/card/index.js';
	import { Checkbox } from '#lib/components/ui/checkbox/index.js';
	import { Label } from '#lib/components/ui/label/index.js';
	import { ScrollArea } from '#lib/components/ui/scroll-area/index.js';
	import { MISSING_CARD } from './optionsHelp.js';
	import MissingNote from './MissingNote.svelte';

	// One dimension of a dataset group (GEO-52), e.g. Sex or Age band: a
	// checkbox per value. The group's members are the cross product of the
	// values ticked in every dimension.
	interface Props {
		name: string;
		values: string[];
		selected: string[];
		onChange: (selected: string[]) => void;
		missing?: boolean;
	}

	let { name, values, selected, onChange, missing = false }: Props = $props();

	let lastClicked = $state<number | null>(null);
	const allSelected = $derived(selected.length === values.length);

	function toggle(index: number, event?: MouseEvent) {
		const value = values[index];
		const adding = !selected.includes(value);
		let next: string[];
		if (event?.shiftKey && lastClicked !== null) {
			const range = values.slice(Math.min(lastClicked, index), Math.max(lastClicked, index) + 1);
			next = adding ? [...new Set([...selected, ...range])] : selected.filter((v) => !range.includes(v));
		} else {
			next = adding ? [...selected, value] : selected.filter((v) => v !== value);
		}
		lastClicked = index;
		// Kept in the group's order
		onChange(values.filter((v) => next.includes(v)));
	}

	function toggleAll() {
		lastClicked = null;
		onChange(allSelected ? [] : [...values]);
	}
</script>

<Card.Root class="w-56 max-w-full gap-2 {missing ? MISSING_CARD : ''}">
	<Card.Header class="pb-0">
		<Card.Title class="text-sm">
			{name}
			<span class="ml-1 text-xs text-muted-foreground">({selected.length}/{values.length})</span>
		</Card.Title>
		{#if missing}<MissingNote />{/if}
	</Card.Header>
	<Card.Content class="pt-0">
		<ScrollArea class={values.length > 10 ? 'h-64' : ''}>
			<div class="space-y-2 pr-3">
				<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
				<div class="flex cursor-pointer items-center gap-2 border-b pb-2" onclick={toggleAll}>
					<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
					<span onclick={(e) => e.stopPropagation()}>
						<Checkbox checked={allSelected} onCheckedChange={toggleAll} aria-label="All {name}" />
					</span>
					<Label class="cursor-pointer text-xs font-bold">All</Label>
				</div>
				{#each values as value, i (value)}
					<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
					<div class="flex cursor-pointer items-center gap-2" onclick={(e) => toggle(i, e)}>
						<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
						<span onclick={(e) => { e.stopPropagation(); toggle(i, e); }}>
							<Checkbox checked={selected.includes(value)} onCheckedChange={() => {}} aria-label="{name}: {value}" />
						</span>
						<Label class="cursor-pointer select-none text-xs font-normal">{value}</Label>
					</div>
				{/each}
			</div>
		</ScrollArea>
	</Card.Content>
</Card.Root>
```

- [ ] **Step 3: Create GroupOptions**

Create `frontend/src/lib/components/datasets/GroupOptions.svelte`:

```svelte
<script lang="ts">
	import { get } from 'svelte/store';
	import { cart } from '#lib/stores/cart.js';
	import { datasetChoices } from '#lib/stores/datasetChoices.js';
	import { fetchDatasetGroup, type DatasetGroupDetail } from '#lib/api.js';
	import { Button } from '#lib/components/ui/button/index.js';
	import DatasetMetadata from './DatasetMetadata.svelte';
	import RasterOptions from './RasterOptions.svelte';
	import DimensionCard from './DimensionCard.svelte';
	import {
		emptyGroupSelection,
		groupCartItems,
		groupColumns,
		groupComplete,
		groupHasPeriods,
		groupKey,
		groupStarted,
		selectedMembers,
		selectionFromItems,
		type GroupSelection
	} from '#lib/utils/datasetGroups.js';

	// A dataset group's options on Customize (GEO-52). Every ticked
	// combination becomes an ordinary raster entry for that member, kept in
	// the cart as the ticks change, like a raster dataset's options.
	interface Props {
		name: string;
		citeOpen?: boolean;
		moreOpen?: boolean;
	}

	let { name, citeOpen = $bindable(false), moreOpen = $bindable(false) }: Props = $props();

	let detail = $state<DatasetGroupDetail | null>(null);
	let loadError = $state<string | null>(null);
	let selection = $state<GroupSelection>({ extractTypes: [], resources: [], dimensions: {} });

	$effect(() => {
		const wanted = name;
		detail = null;
		loadError = null;
		let cancelled = false;
		fetchDatasetGroup(wanted)
			.then((d) => {
				if (cancelled) return;
				selection =
					selectionFromItems(d, get(cart)) ??
					structuredClone(datasetChoices.get(groupKey(wanted))?.groupSelection) ??
					emptyGroupSelection(d.order);
				detail = d;
			})
			.catch((err) => {
				if (!cancelled) loadError = err.message;
			});
		return () => {
			cancelled = true;
		};
	});

	function apply(next: GroupSelection) {
		selection = next;
		const d = detail;
		if (!d) return;
		const plain = $state.snapshot(next) as GroupSelection;
		if (groupComplete(d, plain)) {
			cart.setGroupItems(d.name, groupCartItems(d, plain, get(cart)));
			datasetChoices.clear(groupKey(d.name));
		} else {
			cart.setGroupItems(d.name, []);
			if (groupStarted(plain)) datasetChoices.save(groupKey(d.name), { groupSelection: plain });
			else datasetChoices.clear(groupKey(d.name));
		}
	}

	const complete = $derived(detail ? groupComplete(detail, selection) : false);
	const started = $derived(groupStarted(selection));
	const columns = $derived(detail ? groupColumns(detail, selection) : 0);
	const memberCount = $derived(detail ? selectedMembers(detail, selection).length : 0);
	const missingDims = $derived(
		detail ? Object.keys(detail.order).filter((d) => (selection.dimensions[d]?.length ?? 0) === 0) : []
	);
	const missingPeriods = $derived(!!detail && groupHasPeriods(detail) && selection.resources.length === 0);
	const missingText = $derived(
		[
			selection.extractTypes.length === 0 ? 'a measure' : null,
			...missingDims.map((d) => `a ${d} value`),
			missingPeriods ? 'a time period' : null
		]
			.filter(Boolean)
			.join(', ')
	);
</script>

{#if loadError}
	<div class="px-4 py-6">
		<p class="font-bold text-destructive">Failed to load this dataset group</p>
		<p class="mt-2 text-sm text-muted-foreground">{loadError}</p>
	</div>
{:else if !detail}
	<div class="flex h-full items-center justify-center">
		<p class="text-muted-foreground">Loading dataset details...</p>
	</div>
{:else}
	<div class="border-b bg-muted/30 px-4 py-3">
		<h2>{detail.title ?? detail.name}</h2>
		{#if detail.description}
			<p class="mt-1 text-sm text-muted-foreground">{detail.description}</p>
		{/if}
		<p class="mt-1 text-xs text-muted-foreground">
			{detail.members.length} datasets, one for each combination of {Object.keys(detail.order).join(' and ')}.
		</p>
		<DatasetMetadata dataset={detail} bind:citeOpen bind:moreOpen />
	</div>

	<div class="sticky top-0 z-10 border-b bg-background pb-3">
		<h3 class="px-4 pt-4 text-base font-semibold">Select Dataset Options</h3>
		<div class="flex items-center gap-2 px-4 pt-1 text-sm" aria-live="polite">
			{#if complete}
				<span>
					In your request: {memberCount} dataset{memberCount === 1 ? '' : 's'},
					{columns.toLocaleString()} column{columns === 1 ? '' : 's'} per feature
				</span>
			{:else}
				<span class="text-muted-foreground">Not in your request yet. Choose {missingText}.</span>
			{/if}
			<Button
				variant="ghost"
				size="sm"
				class="ml-auto text-muted-foreground"
				disabled={!started}
				onclick={() => apply(emptyGroupSelection(detail!.order))}
			>
				Reset
			</Button>
		</div>
	</div>

	<RasterOptions
		dataset={detail}
		options={{ extractTypes: selection.extractTypes, resources: selection.resources }}
		onOptionsChange={(o) => apply({ ...selection, ...o })}
		missing={{ measure: started && selection.extractTypes.length === 0, periods: started && missingPeriods }}
		columnFactor={memberCount}
	>
		{#snippet splits()}
			{#each Object.entries(detail!.order) as [dim, values] (dim)}
				<DimensionCard
					name={dim}
					{values}
					selected={selection.dimensions[dim] ?? []}
					missing={started && missingDims.includes(dim)}
					onChange={(picked) => apply({ ...selection, dimensions: { ...selection.dimensions, [dim]: picked } })}
				/>
			{/each}
		{/snippet}
	</RasterOptions>
{/if}
```

If `DatasetMetadata`'s `dataset` prop is typed `DatasetDetail`, widen it to `DatasetDetail | DatasetGroupDetail` (it reads only citation, source, licence, resolution, version, details, dates, `processing_class`, `variable_description`, `is_global`, all present on both). `bbox` is optional there; a group passes none.

- [ ] **Step 4: Wire into CustomizeStep**

In `CustomizeStep.svelte`:

1. Imports:

```ts
	import GroupOptions from '#lib/components/datasets/GroupOptions.svelte';
	import {
		buildEntries,
		groupKey,
		groupNameFromKey,
		type GroupEntry
	} from '#lib/utils/datasetGroups.js';
```

2. State, next to `selectedDatasetSummary`:

```ts
	// The open dataset group (GEO-52), instead of a dataset
	let selectedGroup = $state<GroupEntry | null>(null);
	const entries = $derived(buildEntries(datasets));
```

3. In `handleDatasetSelect`, after `openDetail();` add `selectedGroup = null;`, and change the early return to `if (dataset.name === selectedDatasetSummary?.name && !selectedGroup) return;` — place `selectedGroup = null` after that check:

```ts
	function handleDatasetSelect(dataset: DatasetSummary) {
		openDetail();
		if (dataset.name === selectedDatasetSummary?.name && !selectedGroup) return;
		selectedGroup = null;
		// …existing body unchanged…
	}

	function handleGroupSelect(entry: GroupEntry) {
		openDetail();
		selectedDatasetDetail = null;
		selectedDatasetSummary = null;
		selectedGroup = entry;
	}
```

4. `unsavedNames`: change the first check to

```ts
			if (choices.rasterOptions || choices.groupSelection) {
```

5. `unfinishedElsewhere`: name groups by title and open them:

```ts
	const unfinishedElsewhere = $derived(
		[...unsavedNames]
			.filter((name) => name !== selectedDatasetSummary?.name && name !== (selectedGroup && groupKey(selectedGroup.group.name)))
			.map((name) => {
				const groupName = groupNameFromKey(name);
				const group = groupName ? (entries.find((e) => e.kind === 'group' && e.group.name === groupName) as GroupEntry | undefined) : undefined;
				const summary = groupName ? null : (datasets.find((d) => d.name === name) ?? null);
				return { name, title: group?.group.title ?? summary?.title ?? name, summary, group };
			})
	);
```

and in the notice button's `onclick`:

```ts
				onclick={() => {
					const first = unfinishedElsewhere.find((d) => d.summary || d.group);
					if (first?.group) handleGroupSelect(first.group);
					else if (first?.summary) handleDatasetSelect(first.summary);
				}}
```

6. Opening from Review's link: in the `page.state.dataset` effect, before `const dataset = datasets.find(...)`:

```ts
		const groupName = groupNameFromKey(wanted);
		if (groupName) {
			const entry = entries.find((e) => e.kind === 'group' && e.group.name === groupName) as GroupEntry | undefined;
			if (entry) {
				openedFromLink = true;
				untrack(() => handleGroupSelect(entry));
			}
			return;
		}
```

7. Tag member items rebuilt without their group, in the dataset-loading `.then`, after `categories = cats;`:

```ts
				const tags = new Map<string, NonNullable<CartItem['group']>>();
				for (const e of buildEntries(ds)) {
					if (e.kind !== 'group') continue;
					for (const m of e.members) {
						tags.set(m.name, { name: e.group.name, title: e.group.title, size: e.members.length, dimensions: m.group!.dimensions });
					}
				}
				if (tags.size) cart.tagGroups(tags);
```

8. Selector props:

```svelte
				<DatasetSelector
					{datasets}
					{categories}
					selectedDataset={selectedDatasetSummary}
					onSelect={handleDatasetSelect}
					selectedGroupName={selectedGroup?.group.name ?? null}
					onSelectGroup={handleGroupSelect}
					{outOfRangeNames}
					{unsavedNames}
					columnCounts={columnsByDataset($cart)}
					{boundarySets}
				/>
```

9. Narrow-screen "Done": change the condition to
`{#if (selectedDatasetSummary && inRequestNames.has(selectedDatasetSummary.name)) || (selectedGroup && $cart.some((i) => i.group?.name === selectedGroup!.group.name))}`.

10. Centre panel: wrap the existing `{#if !selectedDatasetDetail && !detailLoading} … {/if}` chain so a group comes first:

```svelte
			{#if selectedGroup}
				{#key selectedGroup.group.name}
					<GroupOptions name={selectedGroup.group.name} bind:citeOpen={metadataCiteOpen} bind:moreOpen={metadataMoreOpen} />
				{/key}
				<div class="h-12" aria-hidden="true"></div>
				<MoreOptionsHint scroller={optionsPane} />
			{:else if !selectedDatasetDetail && !detailLoading}
				<!-- existing content unchanged from here -->
```

(The existing first `{#if` becomes `{:else if`; the closing `{/if}` stays.)

11. `clearAllDatasets` already calls `datasetChoices` clearing and empties the cart; check it calls `datasetChoices.clearAll()` (so group choices go too) and add `selectedGroup = null;` there if it resets the selected dataset.

- [ ] **Step 5: Type-check**

Run: `sudo docker compose exec frontend bun run check`
Expected: 0 errors.

- [ ] **Step 6: Commit (only after the user approves)**

```bash
git add frontend/src/lib/components/datasets/RasterOptions.svelte frontend/src/lib/components/datasets/DimensionCard.svelte frontend/src/lib/components/datasets/GroupOptions.svelte frontend/src/lib/components/datasets/DatasetMetadata.svelte frontend/src/lib/components/steps/CustomizeStep.svelte
git commit -m "Dataset group options on Customize (GEO-52)"
```

---

### Task 8: One Review line per group

**Goal:** Review lists a group's cart items as one card with the group title, the summary line, the total columns, "Edit options" (back to the group on Customize) and remove (all its items).

**Files:**
- Modify: `frontend/src/lib/components/steps/ReviewStep.svelte` (script near `removeItem` ~line 292; list at ~line 755)

**Acceptance Criteria:**
- [ ] `{#each $cart as item, i}` becomes `{#each reviewRows($cart) as row}`; `kind: 'item'` rows render exactly the current card using `row.item` and `row.index`.
- [ ] A `kind: 'group'` row renders one card: group title (not editable), `groupSummaryLine(row.items, order)`, total columns, "Edit options" → `goToStep('search', { dataset: groupKey(name) })` (or `goToStep('map')` when Customize isn't available, as `editItem` does), and a remove button → `cart.setGroupItems(name, [])` + `datasetChoices.clear(groupKey(name))`.
- [ ] The heading's "N columns across M dataset selections" counts a group as one selection.
- [ ] `bun run check` reports no errors.

**Verify:** `sudo docker compose exec frontend bun run check` → 0 errors; Review shows one line per group in Task 9.

**Steps:**

- [ ] **Step 1: Script**

Add imports:

```ts
	import { groupKey, groupSummaryLine, reviewRows } from '#lib/utils/datasetGroups.js';
```

The summary line needs each dimension's value order. Members' `DatasetDetail`s are already fetched into `details` by name; their `other.group` isn't exposed there, so derive order from the cart items' own dimension values in first-seen order, which follow the group order because `groupCartItems` writes members in order:

```ts
	/** A group's dimension values in the order its entries list them (GEO-52). */
	function orderOf(items: CartItem[]): Record<string, string[]> {
		const order: Record<string, string[]> = {};
		for (const i of items) {
			for (const [dim, v] of Object.entries(i.group?.dimensions ?? {})) {
				order[dim] ??= [];
				if (!order[dim].includes(v)) order[dim].push(v);
			}
		}
		return order;
	}

	function editGroup(name: string) {
		if ($canCustomize) goToStep('search', { dataset: groupKey(name) });
		else goToStep('map');
	}

	function removeGroup(name: string) {
		cart.setGroupItems(name, []);
		datasetChoices.clear(groupKey(name));
	}

	const selectionCount = $derived(reviewRows($cart).length);
```

(Import `type CartItem` from `#lib/stores/cart.js` if the file doesn't already.)

- [ ] **Step 2: Markup**

Change the heading count to `{plural(totalColumns, 'column')} across {plural(selectionCount, 'dataset selection')}`.

Wrap the list:

```svelte
				{#each reviewRows($cart) as row (row.kind === 'item' ? `i${row.index}` : `g${row.group.name}`)}
					{#if row.kind === 'group'}
						{@const cols = row.items.reduce((n, it) => n + entryColumns(it), 0)}
						<Card.Root>
							<Card.Header class="pb-3">
								<div class="flex min-w-0 items-center gap-3">
									<div class="min-w-0 flex-1 pl-11">
										<p class="font-bold">{row.group.title}</p>
										<p class="text-xs text-muted-foreground">{groupSummaryLine(row.items, orderOf(row.items))}</p>
									</div>
									<span class="shrink-0 text-xs tabular-nums text-muted-foreground">{plural(cols, 'column')}</span>
									<Button variant="ghost" size="sm" class="shrink-0 text-muted-foreground" onclick={() => editGroup(row.group.name)}>
										<Pencil />
										Edit options
									</Button>
									<Button
										variant="ghost"
										size="icon-sm"
										onclick={() => removeGroup(row.group.name)}
										class="text-muted-foreground hover:text-destructive"
										aria-label="Remove {row.group.title}"
									>
										<Trash2 />
									</Button>
								</div>
							</Card.Header>
						</Card.Root>
					{:else}
						{@const item = row.item}
						{@const i = row.index}
						<!-- the existing <Card.Root> … </Card.Root> for one item, unchanged -->
					{/if}
				{/each}
```

Move the existing per-item `Card.Root` unchanged into the `{:else}` branch; it keeps using `item` and `i`.

- [ ] **Step 3: Type-check**

Run: `sudo docker compose exec frontend bun run check`
Expected: 0 errors.

- [ ] **Step 4: Commit (only after the user approves)**

```bash
git add frontend/src/lib/components/steps/ReviewStep.svelte
git commit -m "One Review line per dataset group (GEO-52)"
```

---

### Task 9: End-to-end check with a small test group

**Goal:** On the local stack, ingest a 2 × 2 test group built from an existing yearly raster, select 2 sexes × 2 bands × 2 years with one measure in the UI, submit, and confirm the request has 8 tasks and 8 columns for that measure.

> **USER-ORDERED GATE — NON-SKIPPABLE.** This task was requested by the user in the current conversation. It MUST NOT be closed by walking around it, by declaring it "verified inline", or by substituting a cheaper check. Close only after every item in `acceptanceCriteria` has been re-validated independently, with output captured.

**Files:**
- Create (scratch, not committed): `/tmp/claude-1000/s/197846977228/scratchpad/wp_test_group_ingest.json`

**Acceptance Criteria:**
- [ ] `ingest_dataset <group json>` creates 4 datasets, each with `other.group.name == "wp_test"`.
- [ ] `GET /api/datasets/groups/wp_test/` returns 4 members, shared measures and the shared years.
- [ ] Customize lists "WorldPop test" once (not 4 rows), with "4 datasets".
- [ ] Ticking Female, Male × 0–1, 1–4 × 2 years × one measure shows "4 datasets, 8 columns per feature" and Review shows one line ending "→ 8 columns".
- [ ] After submitting, the request has 8 extract tasks and the results have 8 columns for that measure (one per member × year).
- [ ] Re-opening the group from Review's "Edit options" shows the same ticks.
- [ ] The four test datasets are deleted afterwards.

**Verify:** the `djm shell` count queries in Step 5 print `4`, `8`, and the results header check lists 8 columns.

**Steps:**

- [ ] **Step 1: Pick a small yearly raster already on the local data volume**

```bash
sudo docker compose exec backend uv run python manage.py shell -c "
from datasets.models import Dataset
for d in Dataset.objects.filter(type='raster', temporal_type='year').order_by('name')[:10]:
    print(d.name, d.path, d.file_mask, d.resources.count())
"
```

Pick one with at least 2 years; note its `path` and `file_mask`.

- [ ] **Step 2: Write the test group JSON**

The four members must have distinct `path`s (`Dataset.path` is unique). Create four symlinked directories pointing at the chosen dataset's directory inside the backend container (e.g. `sudo docker compose exec backend sh -c 'for m in f_0 f_1 m_0 m_1; do ln -s <path> /tmp/wp_test_$m; done'`), then write the JSON with `group.name: "wp_test"`, `order: {"Sex": ["Female","Male"], "Age band": ["0–1","1–4"]}`, `defaults` copied from the chosen dataset's ingest fields (`type`, `file_extension`, `processing_options` with `active: true, public: true`), `active: true`, `public: true`, and four members `wp_test_f_0 … wp_test_m_1` with `path: /tmp/wp_test_<m>` and the chosen `file_mask`. Copy it into the container (`sudo docker compose cp <json> backend:/tmp/`).

- [ ] **Step 3: Ingest and check the API**

```bash
sudo docker compose exec backend uv run python manage.py ingest_dataset /tmp/wp_test_group_ingest.json
curl -s localhost/api/datasets/groups/wp_test/ | python3 -m json.tool | head -40
```

Use the port the local frontend/nginx serves on (see `docker-compose.yml`). Expected: 4 members, the measures and years.

- [ ] **Step 4: Walk the UI**

Open the local app, choose a small boundary set, go to Customize, and check the acceptance criteria rows 3, 4 and 6 by eye. Submit the request.

- [ ] **Step 5: Count tasks and columns**

```bash
sudo docker compose exec backend uv run python manage.py shell -c "
from requests_app.models import Request  # adjust to the actual app/model names
r = Request.objects.order_by('-submit_time').first()
print(r.id, r.tasks.count())
"
```

Find the real request and task model names with `grep -rn "class .*Request\b\|class .*Task\b" backend/*/models.py` first. Expected task count: 8. Then open the finished results CSV and confirm 8 columns for the chosen measure.

- [ ] **Step 6: Clean up**

```bash
sudo docker compose exec backend uv run python manage.py shell -c "
from datasets.models import Dataset
print(Dataset.objects.filter(other__group__name='wp_test').delete())
"
sudo docker compose exec backend sh -c 'rm -f /tmp/wp_test_*'
```

This is the local dev database only. Never run it against prod.

---

## Out of this plan

- The geo-datasets WorldPop age/sex flow and the two group JSONs (spec section 4) get their own plan in the geo-datasets repo.
- Ingesting the WorldPop groups into staging/prod, and any prod writes, need the user's explicit go-ahead.
