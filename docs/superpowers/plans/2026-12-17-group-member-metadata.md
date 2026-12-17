# Group Member Metadata Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers-extended-cc:subagent-driven-development (recommended) or superpowers-extended-cc:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let dataset group members differ in units, resolution, processing notes, citation and source link, with the Customize page showing each member's value. Fix the Customize dataset count. Turn nine families of existing datasets into groups.

**Architecture:**
- Ingest validation in `expand_dataset_group` enforces fields that must match and copies `group.citation` / `group.source_url` into `other.group`.
- `DatasetGroupView` reports which fields vary and carries the per-member values.
- Pure helpers in `datasetGroups.ts` decide which dimension a field follows. `DimensionCard`, `GroupOptions` and `DatasetMetadata` render the result.
- A one-off script builds the nine group JSONs in geo-datasets from the existing standalone JSONs. A second script checks the expanded members against the originals.

**Tech Stack:** Django 5 / DRF (backend, `uv`), SvelteKit 5 runes + bun (frontend), plain JSON (geo-datasets).

**Spec:** `docs/superpowers/specs/2026-12-17-group-member-metadata-design.md`

**User decisions (already made):**
- "Units only" scope: members may differ in units, resolution, processing notes, citation and source URL. Source name, licence and type must match.
- Differing citations: a group-level placeholder citation (`group.citation`) with the shared text, plus a note to cite each dataset's own citation. Members keep their exact citations.
- All nine groups approved as listed in the spec, including source-suffixed elevation/slope titles and the unified wind citation.
- Customize dataset count should count members inside groups, matching the boundary page.
- No commits, pushes, PRs or prod ingests without explicit user approval. Every "Commit" step below is replaced by "leave uncommitted".

**Repos and paths:**
- GeoQuery worktree: `/home/userx/work/geoquery/geoquery-update/.worktrees/group-metadata` (branch `group-varying-metadata`). Called `$GQ` below.
- geo-datasets worktree: `/home/userx/git/geo-datasets/.worktrees/group-more-datasets` (branch `group-more-datasets` from `master`, created in Task 5). Called `$GEO` below.
- Scratch scripts: `/tmp/claude-1000/s/197846977228/scratchpad/groups/`. Called `$SCRATCH` below.

**How tests run here:**
- Backend `SimpleTestCase` runs on the host:
  `cd $GQ/backend && env DJANGO_SECRET_KEY=test-only-key DEBUG=True uv run python manage.py test <label>`
- DB-backed tests (`TestCase`) need Docker. Docker needs `sudo`, which is passwordless here, and the stack is usually down. From `$GQ`:
  ```bash
  cp /home/userx/work/geoquery/geoquery-update/.env $GQ/.env
  sudo docker compose up -d db backend
  ```
  Check it is up with `sudo docker compose exec -T backend echo ok`. Then run:
  `sudo docker compose exec -T backend uv run python manage.py test <label> -v 2`
  - `.env` is gitignored. Never print its contents.
  - Stop the stack with `sudo docker compose down` when done.
- Frontend unit tests run on the host: `cd $GQ/frontend && bun test <file>`. Type check: `bun run check`. `node_modules` is already installed in the worktree.

---

### Task 1: Ingest validation and group-level citation/source URL

**Goal:** `expand_dataset_group` rejects groups whose members differ in source name, licence, licence URL or type, or in citation without a `group.citation`, and copies `group.citation` / `group.source_url` into each member's `other.group`.

**Files:**
- Modify: `$GQ/backend/datasets/ingest.py` (above `expand_dataset_group` at ~line 437, and its `group_meta` / `expanded` section at ~lines 502–528)
- Test: `$GQ/backend/datasets/tests/test_groups.py` (`GroupExpansionTests`, `GroupValidationTests`)

**Acceptance Criteria:**
- [ ] A group whose members' `license` differ raises `DatasetGroupError` containing `license differs between members: 'CC BY 4.0', 'CC BY-NC 4.0'`.
- [ ] A missing `source_name` on one member, with a value on another, is reported as a difference (`'Other', None`).
- [ ] Differing member citations without `group.citation` raise `members have different citations; set group.citation`. With `group.citation` set, they expand, and the member keeps its own `citation`.
- [ ] `group.citation` / `group.source_url` appear in `other.group` only when given, so existing groups' `other.group` is unchanged.
- [ ] A non-string `group.source_url` raises `group.source_url must be a string`.
- [ ] Members may differ in `variable_description`, `details` and `source_url` without error.
- [ ] All `GroupExpansionTests` and `GroupValidationTests` pass.

**Verify:** `cd $GQ/backend && env DJANGO_SECRET_KEY=test-only-key DEBUG=True uv run python manage.py test datasets.tests.test_groups.GroupExpansionTests datasets.tests.test_groups.GroupValidationTests` → `OK`

**Steps:**

- [ ] **Step 1: Update the existing test that relied on members differing in licence**

In `GroupExpansionTests.test_defaults_are_merged_and_member_fields_win`, replace the body with:

```python
    def test_defaults_are_merged_and_member_fields_win(self):
        data = group_json()
        data["defaults"]["variable_description"] = "people"
        data["members"][0]["variable_description"] = "people per km²"
        members = expand_dataset_group(data)
        self.assertEqual(len(members), 4)
        self.assertEqual(members[0]["variable_description"], "people per km²")
        self.assertEqual(members[1]["variable_description"], "people")
        self.assertEqual(members[1]["license"], "CC BY 4.0")
        self.assertEqual(members[1]["type"], "raster")
        self.assertNotIn("dimensions", members[0])
```

- [ ] **Step 2: Add the failing tests to `GroupValidationTests`**

Append to the class (it already has an `assertInvalid` helper):

```python
    def test_shared_fields_must_match(self):
        data = group_json()
        data["members"][0]["license"] = "CC BY-NC 4.0"
        data["members"][1]["source_name"] = "Other"
        self.assertInvalid(
            data,
            "license differs between members: 'CC BY 4.0', 'CC BY-NC 4.0'",
            "source_name differs between members: 'Other', None",
        )

    def test_differing_citations_need_a_group_citation(self):
        data = group_json()
        data["members"][0]["citation"] = "A (2025)"
        self.assertInvalid(data, "members have different citations; set group.citation")
        data["group"]["citation"] = "A and B (2025)"
        members = expand_dataset_group(data)
        self.assertEqual(members[0]["citation"], "A (2025)")
        self.assertEqual(members[0]["other"]["group"]["citation"], "A and B (2025)")
        self.assertNotIn("source_url", members[0]["other"]["group"])

    def test_group_overrides_must_be_strings(self):
        data = group_json()
        data["group"]["source_url"] = ["https://a"]
        self.assertInvalid(data, "group.source_url must be a string")

    def test_units_notes_and_source_url_may_differ(self):
        data = group_json()
        data["members"][0]["variable_description"] = "mm"
        data["members"][0]["details"] = "Notes"
        data["members"][0]["source_url"] = "https://a"
        member = expand_dataset_group(data)[0]
        self.assertEqual(member["variable_description"], "mm")
        self.assertEqual(member["source_url"], "https://a")
```

- [ ] **Step 3: Run them to verify they fail**

Run: `cd $GQ/backend && env DJANGO_SECRET_KEY=test-only-key DEBUG=True uv run python manage.py test datasets.tests.test_groups.GroupValidationTests`
Expected: FAIL. `test_shared_fields_must_match` and `test_differing_citations_need_a_group_citation` fail because no `DatasetGroupError` is raised, and `test_group_overrides_must_be_strings` fails the same way.

- [ ] **Step 4: Implement**

In `ingest.py`, directly above `def expand_dataset_group`, add:

```python
# A group's members must agree on these; the group page shows one value of each
GROUP_SHARED_FIELDS = ("source_name", "license", "license_url", "type")
# Group-level stand-ins the group page shows when members' own values differ;
# members keep their own, which downloads, request docs and the MCP use
GROUP_OVERRIDE_KEYS = ("citation", "source_url")


def _member_consistency_errors(members: list[dict], group: dict) -> list[str]:
    """Problems with what a group's members must share. A missing value counts
    as a value, so a licence on one member and none on another is reported."""
    errors = []
    for field in GROUP_SHARED_FIELDS:
        values = sorted({repr(m.get(field)) for m in members})
        if len(values) > 1:
            errors.append(f"{field} differs between members: {', '.join(values)}")
    for key in GROUP_OVERRIDE_KEYS:
        if key in group and not isinstance(group[key], str):
            errors.append(f"group.{key} must be a string")
    if len({m.get("citation") for m in members}) > 1 and not group.get("citation"):
        errors.append("members have different citations; set group.citation")
    return errors
```

In `expand_dataset_group`, replace

```python
    group_meta = {k: group.get(k) for k in ("name", "title", "description", "order")}
```

with

```python
    group_meta = {k: group.get(k) for k in ("name", "title", "description", "order")}
    group_meta.update({k: group[k] for k in GROUP_OVERRIDE_KEYS if k in group})
```

Then, still inside `if not errors:`, after the `for member in members:` loop that fills `expanded` ends (just before the outer `if errors:` raise), add:

```python
        errors.extend(_member_consistency_errors(expanded, group))
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `cd $GQ/backend && env DJANGO_SECRET_KEY=test-only-key DEBUG=True uv run python manage.py test datasets.tests.test_groups.GroupExpansionTests datasets.tests.test_groups.GroupValidationTests`
Expected: `OK` (19 tests).

- [ ] **Step 6: Leave uncommitted** (user approval required for commits).

---

### Task 2: Group endpoint reports varying metadata

**Goal:** `GET /api/datasets/groups/<name>/` returns `varies`, a list of the fields among `variable_description`, `details`, `resolution`, `citation` and `source_url` whose values differ between visible members. For each such field, the top-level value is the group override (`citation`, `source_url`) or `null`, and each `members[]` entry carries its own value.

**Files:**
- Modify: `$GQ/backend/datasets/views.py` (`DatasetGroupView`, ~lines 189–262)
- Test: `$GQ/backend/datasets/tests/test_groups.py` (`GroupEndpointTests`, ~line 301)

**Acceptance Criteria:**
- [ ] A group whose members agree returns `varies: []`, and `members[]` entries have no extra keys.
- [ ] Members differing in all five fields give `varies == ["variable_description", "details", "resolution", "citation", "source_url"]`, top-level `citation` equal to the group's `citation` override, and `variable_description`, `details`, `resolution` and `source_url` all `null`.
- [ ] Each member entry carries its own values; `resolution` is the serializer's float (0.5, 0.0083).
- [ ] A field that matches stays shared while another varies.
- [ ] All `datasets.tests.test_groups` tests pass, including `test_query_count_does_not_grow_with_members`.

**Verify:** `cd $GQ && sudo docker compose exec -T backend uv run python manage.py test datasets.tests.test_groups -v 2` → `OK`

**Steps:**

- [ ] **Step 1: Let the test helper set per-member fields**

Replace `GroupEndpointTests.member`'s signature and `Dataset.objects.create(...)` call with:

```python
    def member(self, name, sex, years, measures, public=True, order=None,
               other=None, group=None, **fields):
        ds = Dataset.objects.create(
            name=name, path=f"/d/{name}", active=True, public=public, type="raster",
            title=f"WorldPop test: {sex}", temporal_type="year",
            **{"citation": "WorldPop (2025)", **fields},
            other={
                "group": {**GROUP, "dimensions": {"Sex": sex},
                          **({} if order is None else {"order": order}),
                          **(group or {})},
                "resolution": "0.0083",
                **(other or {}),
            },
        )
```

Leave the rest of the method (resources, processing options, `return ds`) unchanged.

- [ ] **Step 2: Add the failing tests to `GroupEndpointTests`**

```python
    def test_nothing_varies_for_a_uniform_group(self):
        self.member("wp_f", "Female", [2015], ["sum"])
        self.member("wp_m", "Male", [2015], ["sum"])
        data = self.get()
        self.assertEqual(data["varies"], [])
        self.assertEqual(data["citation"], "WorldPop (2025)")
        self.assertNotIn("variable_description", data["members"][0])

    def test_differing_metadata_is_listed_per_member(self):
        self.member("wp_f", "Female", [2015], ["sum"], variable_description="mm",
                    details="From A", other={"resolution": "0.5"}, citation="A (2025)",
                    source_url="https://a", group={"citation": "A and B (2025)"})
        self.member("wp_m", "Male", [2015], ["sum"], variable_description="°C",
                    details="From B", citation="B (2025)", source_url="https://b")
        data = self.get()
        self.assertEqual(
            data["varies"],
            ["variable_description", "details", "resolution", "citation", "source_url"],
        )
        self.assertEqual(data["citation"], "A and B (2025)")
        for field in ("variable_description", "details", "resolution", "source_url"):
            self.assertIsNone(data[field], field)
        by = {m["name"]: m for m in data["members"]}
        self.assertEqual(by["wp_f"]["variable_description"], "mm")
        self.assertEqual(by["wp_m"]["variable_description"], "°C")
        self.assertEqual(by["wp_f"]["resolution"], 0.5)
        self.assertEqual(by["wp_m"]["resolution"], 0.0083)
        self.assertEqual(by["wp_f"]["citation"], "A (2025)")
        self.assertEqual(by["wp_m"]["source_url"], "https://b")

    def test_matching_fields_stay_shared_when_others_vary(self):
        self.member("wp_f", "Female", [2015], ["sum"], variable_description="people")
        self.member("wp_m", "Male", [2015], ["sum"], variable_description="people",
                    details="Adjusted")
        data = self.get()
        self.assertEqual(data["varies"], ["details"])
        self.assertEqual(data["variable_description"], "people")
        by = {m["name"]: m for m in data["members"]}
        self.assertEqual(by["wp_m"]["details"], "Adjusted")
        self.assertNotIn("variable_description", by["wp_m"])
```

- [ ] **Step 3: Start the stack and run them to verify they fail**

```bash
cd $GQ && cp /home/userx/work/geoquery/geoquery-update/.env .env && sudo docker compose up -d db backend
sudo docker compose exec -T backend echo ok
sudo docker compose exec -T backend uv run python manage.py test datasets.tests.test_groups.GroupEndpointTests -v 2
```
Expected: the three new tests fail with `KeyError: 'varies'`. The existing tests pass.

- [ ] **Step 4: Implement**

In `DatasetGroupView`, after `_MEMBER_ONLY`, add:

```python
    # Metadata a member may have its own value for. When members differ, the
    # group shows its stand-in (citation, source_url) or nothing, lists the
    # field in `varies`, and each member entry carries its own value.
    _MAY_VARY = ("variable_description", "details", "resolution", "citation", "source_url")
    _GROUP_OVERRIDES = ("citation", "source_url")
```

At the end of `get`, after the `data.update(...)` call and before `return Response(data)`, add:

```python
        varies = [f for f in self._MAY_VARY if len({d.get(f) for d in details}) > 1]
        for field in varies:
            data[field] = group.get(field) if field in self._GROUP_OVERRIDES else None
        data["varies"] = varies
        for entry, d in zip(data["members"], details):
            entry.update({field: d.get(field) for field in varies})
```

`data["members"]` is built from `zip(member_dims, details)`, so it lines up with `details`.

- [ ] **Step 5: Run the whole group test module to verify it passes**

Run: `cd $GQ && sudo docker compose exec -T backend uv run python manage.py test datasets.tests.test_groups -v 2`
Expected: `OK`

- [ ] **Step 6: Leave uncommitted.** Keep the stack up if Task 6 follows soon; otherwise run `sudo docker compose down`.

---

### Task 3: Frontend types and pure helpers

**Goal:** Typed `varies` and per-member fields on the group detail, plus four pure helpers: `varyingBy`, `valuesByDimension`, `groupedList` and `datasetCount`, with `groupVaries` as a small predicate. All are unit-tested.

**Files:**
- Modify: `$GQ/frontend/src/lib/api.ts` (`DatasetGroupMember`, `DatasetGroupDetail`, ~lines 384–401)
- Modify: `$GQ/frontend/src/lib/utils/datasetGroups.ts` (append a section)
- Test: `$GQ/frontend/src/lib/utils/datasetGroups.test.ts` (append a `describe`)

**Acceptance Criteria:**
- [ ] `varyingBy` returns `null` for a field not in `varies`. With one dimension it returns that dimension. With two, it returns the dimension that determines the field (`Variable`, not `Source`), or `null` when neither does.
- [ ] `valuesByDimension` maps values in dimension order, applies the formatter, and gives `null` for empty or missing values.
- [ ] `groupedList({ CH4: '0.05°', CO: '0.05°', NO2: '0.02°', SO2: null })` gives `'CH4, CO: 0.05°; NO2: 0.02°'`.
- [ ] `datasetCount` of one plain dataset and one two-member group is 3.
- [ ] The existing 26 tests still pass.

**Verify:** `cd $GQ/frontend && bun test src/lib/utils/datasetGroups.test.ts` → `0 fail`

**Steps:**

- [ ] **Step 1: Types in `api.ts`**

Above `export interface DatasetGroupMember`, add:

```ts
/** Group metadata a member may have its own value for */
export type VaryingField = 'variable_description' | 'details' | 'resolution' | 'citation' | 'source_url';
```

Add to `DatasetGroupMember`, after `resource_names`:

```ts
	/** Present only for fields listed in DatasetGroupDetail.varies */
	variable_description?: string | null;
	details?: string | null;
	resolution?: number | null;
	citation?: string | null;
	source_url?: string | null;
```

Add to `DatasetGroupDetail`, after `members`:

```ts
	/**
	 * Fields whose value differs between members. For these the shared value
	 * is the group's stand-in (citation, source_url) or null, and members[]
	 * carry their own.
	 */
	varies?: VaryingField[];
```

- [ ] **Step 2: Write the failing tests**

Add `datasetCount`, `groupedList`, `valuesByDimension` and `varyingBy` to the import list from `./datasetGroups`. Add `DatasetGroupMember` and `VaryingField` to the type import from `#lib/api.js`. Then append:

```ts
describe('member metadata that varies', () => {
	const m = (name: string, dims: Record<string, string>, extra: Partial<DatasetGroupMember> = {}): DatasetGroupMember => ({
		name, title: null, dimensions: dims, resource_names: {}, ...extra
	});
	const VARIABLE = { Variable: ['Precipitation', 'Temperature'] };
	const cru = {
		order: VARIABLE,
		varies: ['variable_description'] as VaryingField[],
		members: [
			m('pre', { Variable: 'Precipitation' }, { variable_description: 'mm' }),
			m('tmp', { Variable: 'Temperature' }, { variable_description: '°C' })
		]
	};
	const TWO = { Source: ['GEBCO', 'SRTM'], Variable: ['Elevation', 'Slope'] };
	const terrain = (units: string[]) => ({
		order: TWO,
		varies: ['variable_description'] as VaryingField[],
		members: [
			m('a', { Source: 'GEBCO', Variable: 'Elevation' }, { variable_description: units[0] }),
			m('b', { Source: 'GEBCO', Variable: 'Slope' }, { variable_description: units[1] }),
			m('c', { Source: 'SRTM', Variable: 'Elevation' }, { variable_description: units[2] }),
			m('d', { Source: 'SRTM', Variable: 'Slope' }, { variable_description: units[3] })
		]
	});

	test('a field that does not vary follows no dimension', () => {
		expect(varyingBy(cru, 'details')).toBeNull();
		expect(varyingBy({ ...cru, varies: undefined }, 'variable_description')).toBeNull();
	});

	test('units follow the one dimension', () => {
		expect(varyingBy(cru, 'variable_description')).toBe('Variable');
		expect(valuesByDimension(cru, 'variable_description', 'Variable')).toEqual({ Precipitation: 'mm', Temperature: '°C' });
	});

	test('with two dimensions, the one that determines the field', () => {
		expect(varyingBy(terrain(['m', 'degrees', 'm', 'degrees']), 'variable_description')).toBe('Variable');
		expect(varyingBy(terrain(['m', 'degrees', 'degrees', 'm']), 'variable_description')).toBeNull();
	});

	test('values are formatted and empty ones are null', () => {
		const d = {
			order: VARIABLE,
			varies: ['resolution', 'details'] as VaryingField[],
			members: [
				m('pre', { Variable: 'Precipitation' }, { resolution: 0.5, details: '' }),
				m('tmp', { Variable: 'Temperature' }, { resolution: 0.25, details: 'Notes' })
			]
		};
		expect(valuesByDimension(d, 'resolution', 'Variable', (v) => `${v}°`)).toEqual({ Precipitation: '0.5°', Temperature: '0.25°' });
		expect(valuesByDimension(d, 'details', 'Variable')).toEqual({ Precipitation: null, Temperature: 'Notes' });
	});

	test('groupedList merges values that share a field value', () => {
		expect(groupedList({ CH4: '0.05°', CO: '0.05°', NO2: '0.02°', SO2: null })).toBe('CH4, CO: 0.05°; NO2: 0.02°');
		expect(groupedList({ A: 'x', B: 'y' }, '\n')).toBe('A: x\nB: y');
		expect(groupedList({ A: null })).toBe('');
	});

	test('datasetCount counts every member of a group', () => {
		const entries = buildEntries([summary('plain'), member('wp_f0', 'Female', '0–1'), member('wp_m0', 'Male', '0–1')]);
		expect(entries.length).toBe(2);
		expect(datasetCount(entries)).toBe(3);
		expect(datasetCount([])).toBe(0);
	});
});
```

- [ ] **Step 3: Run them to verify they fail**

Run: `cd $GQ/frontend && bun test src/lib/utils/datasetGroups.test.ts`
Expected: FAIL. `varyingBy`, `valuesByDimension`, `groupedList` and `datasetCount` are not exported.

- [ ] **Step 4: Implement**

In `datasetGroups.ts`, add `VaryingField` to the type import from `#lib/api.js`, then append:

```ts
// ── Metadata that differs between members ─────────────────────

type VaryShape = Pick<DatasetGroupDetail, 'order' | 'members' | 'varies'>;

/** Whether the group's members have different values of the field. */
export const groupVaries = (d: Pick<DatasetGroupDetail, 'varies'>, field: VaryingField) =>
	(d.varies ?? []).includes(field);

/**
 * The dimension a varying field follows: the first whose every value gives a
 * single value of the field among the members carrying it. Null when the
 * field doesn't vary, or when no one dimension determines it.
 */
export function varyingBy(d: VaryShape, field: VaryingField): string | null {
	if (!groupVaries(d, field)) return null;
	for (const [dim, values] of Object.entries(d.order)) {
		const consistent = values.every(
			(value) => new Set(d.members.filter((m) => m.dimensions[dim] === value).map((m) => m[field] ?? null)).size <= 1
		);
		if (consistent) return dim;
	}
	return null;
}

/**
 * {dimension value: the field's value}, in the dimension's order. Empty or
 * missing values are null; values no member carries are left out.
 */
export function valuesByDimension(
	d: VaryShape,
	field: VaryingField,
	dim: string,
	format: (v: string | number) => string | null = String
): Record<string, string | null> {
	const out: Record<string, string | null> = {};
	for (const value of d.order[dim] ?? []) {
		const member = d.members.find((m) => m.dimensions[dim] === value);
		if (!member) continue;
		const raw = member[field];
		out[value] = raw == null || raw === '' ? null : format(raw);
	}
	return out;
}

/**
 * Per-value metadata as one line, values that share a field value merged in
 * order of first appearance: "CH4, CO: 0.05°; NO2: 0.02°". Values with no
 * field value are left out.
 */
export function groupedList(byValue: Record<string, string | null>, separator = '; '): string {
	const merged = new Map<string, string[]>();
	for (const [value, field] of Object.entries(byValue)) {
		if (!field) continue;
		merged.set(field, [...(merged.get(field) ?? []), value]);
	}
	return [...merged].map(([field, values]) => `${values.join(', ')}: ${field}`).join(separator);
}

/** How many datasets the entries hold: each member of a group counts, as on the boundary page. */
export const datasetCount = (entries: DatasetEntry[]) =>
	entries.reduce((n, e) => n + entryDatasets(e).length, 0);
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `cd $GQ/frontend && bun test src/lib/utils/datasetGroups.test.ts`
Expected: `32 pass`, `0 fail`.

- [ ] **Step 6: Leave uncommitted.**

---

### Task 4: Customize page wiring

**Goal:** Show units under each dimension value, show per-value resolution and processing notes, show the group citation note when citations vary, and count members in the Customize dataset count.

**Files:**
- Modify: `$GQ/frontend/src/lib/components/datasets/DimensionCard.svelte`
- Modify: `$GQ/frontend/src/lib/components/datasets/GroupOptions.svelte` (script block, and the `DimensionCard` call ~line 196)
- Modify: `$GQ/frontend/src/lib/components/datasets/DatasetMetadata.svelte`
- Modify: `$GQ/frontend/src/lib/components/datasets/DatasetSelector.svelte` (~line 221)

**Acceptance Criteria:**
- [ ] `DimensionCard` accepts optional `hints` and renders a muted second line under each value that has one. With no `hints` the layout is unchanged.
- [ ] `GroupOptions` passes units as hints to the dimension `varyingBy(detail, 'variable_description')` returns.
- [ ] The `DatasetMetadata` units item reads `Units: vary by <dim>`, or `Units: vary by dataset; see your download's documentation`, or the shared units.
- [ ] Under "More metadata", varying resolution is shown per value (formatted with `formatResolution`), and varying processing notes one value per line.
- [ ] With varying citations, the citation panel shows the group citation and the note: "Each dataset in this group has its own citation. Cite the specific datasets you use; each one's exact citation is in your download's documentation."
- [ ] `DatasetSelector` shows `{datasetCount(filteredEntries)} of {datasetCount(entries)} datasets`.
- [ ] `bun run check` reports 0 errors, and all frontend unit tests pass.

**Verify:** `cd $GQ/frontend && bun run check && bun test` → `svelte-check found 0 errors`. `bun test` shows no new failures: compare with the baseline count recorded in Step 1.

**Steps:**

- [ ] **Step 1: Record baselines**

Run: `cd $GQ/frontend && bun run check 2>&1 | tail -3; bun test 2>&1 | tail -4`
Write down the error, warning, pass and fail counts. They are the baseline: there may be existing failures to leave alone.

- [ ] **Step 2: `DimensionCard.svelte`**

Add to `Props`:

```ts
		/** A second line per value, e.g. its units when they differ by this dimension */
		hints?: Record<string, string | null>;
```

Change the destructuring to `let { name, values, selected, onChange, missing = false, hints }: Props = $props();`

In the `{#each values as value, i (value)}` row, change the outer div's class to
`class="flex cursor-pointer gap-2 {hints ? 'items-start' : 'items-center'}"` and replace the `<Label …>{value}</Label>` line with:

```svelte
						<div class="flex min-w-0 flex-col">
							<Label class="cursor-pointer select-none text-xs font-normal">{value}</Label>
							{#if hints?.[value]}
								<span class="text-[11px] leading-tight text-muted-foreground">{hints[value]}</span>
							{/if}
						</div>
```

- [ ] **Step 3: `GroupOptions.svelte`**

Add `valuesByDimension` and `varyingBy` to the import from `#lib/utils/datasetGroups.js`. After the `partialColumns` derived, add:

```ts
	// Units, when they differ by one dimension, are shown under its values
	const unitsDim = $derived(detail ? varyingBy(detail, 'variable_description') : null);
	const unitHints = $derived(
		detail && unitsDim ? valuesByDimension(detail, 'variable_description', unitsDim) : undefined
	);
```

In the `<DimensionCard` call, add the prop `hints={dim === unitsDim ? unitHints : undefined}`.

- [ ] **Step 4: `DatasetMetadata.svelte`**

Add the imports:

```ts
	import type { VaryingField } from '#lib/api.js';
	import { groupedList, groupVaries, valuesByDimension, varyingBy } from '#lib/utils/datasetGroups.js';
```

After the `sourceLabel` derived, add:

```ts
	// A dataset group whose members have their own units, resolution, notes or citation
	const group = $derived('members' in dataset ? dataset : null);

	/** A varying field per dimension value, or a fallback when no one dimension determines it */
	function perValue(field: VaryingField, separator: string, format?: (v: string | number) => string | null) {
		if (!group) return null;
		const dim = varyingBy(group, field);
		if (!dim) return 'Varies by dataset';
		return groupedList(valuesByDimension(group, field, dim, format), separator) || null;
	}

	let unitsText = $derived.by(() => {
		if (!group || !groupVaries(group, 'variable_description')) return dataset.variable_description;
		const dim = varyingBy(group, 'variable_description');
		return dim ? `vary by ${dim}` : "vary by dataset; see your download's documentation";
	});
	let resolutionText = $derived(
		group && groupVaries(group, 'resolution')
			? perValue('resolution', '; ', (v) => formatResolution(Number(v)))
			: formatResolution(dataset.resolution)
	);
	let notesText = $derived(
		group && groupVaries(group, 'details') ? perValue('details', '\n') : dataset.details?.trim() || null
	);
	let citationsVary = $derived(!!group && groupVaries(group, 'citation'));
```

In `rows`, replace `['Resolution', formatResolution(dataset.resolution)]` with `['Resolution', resolutionText]`, and `['Processing notes', dataset.details?.trim() || null]` with `['Processing notes', notesText]`.

Replace the units block

```svelte
		{#if dataset.variable_description}
			<span aria-hidden="true">·</span>
			<span>Units: {dataset.variable_description}</span>
		{/if}
```

with

```svelte
		{#if unitsText}
			<span aria-hidden="true">·</span>
			<span>Units: {unitsText}</span>
		{/if}
```

In the citation panel, directly before the `<p class="mt-2 text-xs text-muted-foreground">Cite GeoQuery as well…` paragraph, add:

```svelte
			{#if citationsVary}
				<p class="mt-2 text-xs text-muted-foreground">
					Each dataset in this group has its own citation. Cite the specific datasets you use;
					each one's exact citation is in your download's documentation.
				</p>
			{/if}
```

In the "More metadata" `<dd>`, change `<dd>` to `<dd class="whitespace-pre-line">` so per-line notes keep their line breaks.

- [ ] **Step 5: `DatasetSelector.svelte`**

Add `datasetCount` to its import from `#lib/utils/datasetGroups.js`. Add it as a new import line if that module isn't imported yet, and check with `grep -n "datasetGroups" DatasetSelector.svelte`. Replace

```svelte
				{filteredEntries.length} of {entries.length} datasets
```

with

```svelte
				{datasetCount(filteredEntries)} of {datasetCount(entries)} datasets
```

- [ ] **Step 6: Type check and tests**

Run: `cd $GQ/frontend && bun run check 2>&1 | tail -3 && bun test 2>&1 | tail -4`
Expected: errors and failures no higher than the Step 1 baseline, with 0 new errors in the four files touched.

- [ ] **Step 7: Leave uncommitted.**

---

### Task 5: The nine group JSONs in geo-datasets

**Goal:** Nine `dataset_group` ingest JSONs that pass `expand_dataset_group` from `$GQ` (Task 1's rules). Their expanded members match the standalone JSONs they replace, apart from the planned title and wind-citation changes and the added `other.group`. The standalone JSONs are deleted, and `docs/ingest_command_helper.md` and the Global Wind Atlas README point to the group files.

**Files:**
- Create: `$SCRATCH/build_groups.py`, `$SCRATCH/check_groups.py`, `$SCRATCH/update_helper.py` (one-off scripts, not in any repo)
- Create (in `$GEO/datasets/`):
  - `sentinel5p/yearly_group_ingest.json`
  - `distance_to_gb_borders/group_ingest.json`
  - `cru_ts/ingest/monthly_group_ingest.json`
  - `cru_ts/ingest/yearly_group_ingest.json`
  - `malaria_atlas_project/travel_time_to_healthcare_group_ingest.json`
  - `globalwindatlas/group_ingest.json`
  - `distance_to_coast/gshhg_group_ingest.json`
  - `gebco2026/group_ingest.json`
  - `srtm/group_ingest.json`
- Delete: the 21 standalone JSONs listed in `GROUPS` below
- Modify: `$GEO/docs/ingest_command_helper.md`, `$GEO/datasets/globalwindatlas/README.md`, `$GEO/datasets/distance_to_coast/README.md`, `$GEO/datasets/distance_to_water/README.md`

**Acceptance Criteria:**
- [ ] `check_groups.py` prints `ok <file>` for all nine groups and raises no `AssertionError`.
- [ ] `git -C $GEO status --short` shows 9 added group JSONs, 21 deleted standalone JSONs, and the 4 modified docs (ingest helper and three READMEs), and nothing else.
- [ ] `docs/ingest_command_helper.md` has no row linking a deleted file and has one row per group JSON.

**Verify:** `cd $GQ/backend && env DJANGO_SECRET_KEY=test-only-key DEBUG=True GEO=$GEO SCRATCH=$SCRATCH uv run python manage.py shell < $SCRATCH/check_groups.py` → nine `ok …` lines

**Steps:**

- [ ] **Step 1: Create the geo-datasets worktree**

```bash
cd /home/userx/git/geo-datasets && git check-ignore -q .worktrees && git fetch -q origin && git worktree add -q .worktrees/group-more-datasets -b group-more-datasets origin/master
mkdir -p /tmp/claude-1000/s/197846977228/scratchpad/groups
```

- [ ] **Step 2: Write `$SCRATCH/build_groups.py`**

```python
"""Build nine dataset_group ingest JSONs from the standalone ones, then delete
those (one-off). Usage: python build_groups.py <geo-datasets checkout>

Fields equal across a group's members go to defaults; name, title and
short_name always stay on the member."""
import json
import sys
from pathlib import Path

S5P_CITATION = (
    "VITO. (2026). Sentinel-5P Level-3 Yearly Products - V2: "
    "CH4 (https://doi.org/10.71570/f75g-fw96), CO (https://doi.org/10.71570/hsp1-rq52), "
    "HCHO (https://doi.org/10.71570/c3r4-qk51), NO2 (https://doi.org/10.71570/rd1j-qx89), "
    "SO2 (https://doi.org/10.71570/brbk-2r88). Flemish Institute for Technological Research. "
    "Contains modified Copernicus Sentinel data processed by VITO."
)
# The windspeed JSON's citation, verbatim (the power density one differs only
# by a missing space and a trailing slash)
WIND_CITATION = (
    "Wind data obtained from the “Global Wind Atlas 2.0, a free, web-based application "
    "developed, owned and operated by the Technical University of Denmark (DTU) in partnership "
    "with the World Bank Group, utilizing data provided by Vortex, with funding provided by the "
    "Energy Sector Management Assistance Program (ESMAP). https://globalwindatlas.info. "
    "Accessed online 2019-03-05."
)

# members: (standalone JSON under datasets/, dimension value, new title or None)
GROUPS = [
    dict(out="sentinel5p/yearly_group_ingest.json", name="s5p_yearly_terrascope_v2",
         title="Atmospheric Composition, Yearly - Sentinel-5P (Terrascope V2)",
         description="Yearly averages of five atmospheric gases from Sentinel-5P TROPOMI, 2019-2025, composited by VITO's Terrascope (version 2). Units and grid resolution differ by gas.",
         dim="Gas", citation=S5P_CITATION, members=[
             ("sentinel5p/ch4_yearly_raster_ingest.json", "Methane (CH4)", None),
             ("sentinel5p/co_yearly_raster_ingest.json", "Carbon monoxide (CO)", None),
             ("sentinel5p/hcho_yearly_raster_ingest.json", "Formaldehyde (HCHO)", None),
             ("sentinel5p/no2_yearly_raster_ingest.json", "Nitrogen dioxide (NO2)", None),
             ("sentinel5p/so2_yearly_raster_ingest.json", "Sulfur dioxide (SO2)", None)]),
    dict(out="distance_to_gb_borders/group_ingest.json", name="dist_to_gb_borders",
         title="Distance to Administrative Borders (geoBoundaries)",
         description="Distance from each cell to the nearest administrative border at the chosen level, in meters, derived from geoBoundaries.",
         dim="Boundary level", members=[
             ("distance_to_gb_borders/adm0_ingest.json", "Country (ADM0)", None),
             ("distance_to_gb_borders/adm1_ingest.json", "ADM1", None),
             ("distance_to_gb_borders/adm2_ingest.json", "ADM2", None)]),
    dict(out="cru_ts/ingest/monthly_group_ingest.json", name="cru_ts_407_monthly",
         title="Monthly Climate - CRU TS (v4.07)",
         description="Monthly precipitation (mm) and mean temperature (°C) from the Climatic Research Unit's CRU TS v4.07, 1901-2022, at 0.5°.",
         dim="Variable", members=[
             ("cru_ts/ingest/monthly_pre_raster_ingest.json", "Precipitation", None),
             ("cru_ts/ingest/monthly_tmp_raster_ingest.json", "Temperature", None)]),
    dict(out="cru_ts/ingest/yearly_group_ingest.json", name="cru_ts_407_yearly",
         title="Yearly Climate - CRU TS (v4.07)",
         description="Yearly means of monthly precipitation (mm) and temperature (°C) from CRU TS v4.07, 1901-2022, at 0.5°.",
         dim="Variable", members=[
             ("cru_ts/ingest/yearly_pre_raster_ingest.json", "Precipitation", None),
             ("cru_ts/ingest/yearly_tmp_raster_ingest.json", "Temperature", None)]),
    dict(out="malaria_atlas_project/travel_time_to_healthcare_group_ingest.json",
         name="map_travel_time_to_healthcare_2020",
         title="Travel Time to Healthcare Facilities (2019)",
         description="Estimated travel time in minutes to the nearest healthcare facility in 2019, by motorized transport or walking only, from the Malaria Atlas Project.",
         dim="Travel mode", members=[
             ("malaria_atlas_project/motorized_travel_time_to_healthcare_2020_raster_ingest.json", "Motorized", None),
             ("malaria_atlas_project/walking_travel_time_to_healthcare_2020_raster_ingest.json", "Walking only", None)]),
    dict(out="globalwindatlas/group_ingest.json", name="globalwindatlas",
         title="Wind Resource Potential (Global Wind Atlas)",
         description="Wind speed and wind power density potential at 50 m height, from the Global Wind Atlas 2.0.",
         dim="Variable", override={"citation": WIND_CITATION}, members=[
             ("globalwindatlas/ws_raster_ingest.json", "Wind speed", None),
             ("globalwindatlas/pd_raster_ingest.json", "Power density", None)]),
    dict(out="distance_to_coast/gshhg_group_ingest.json", name="gshhg_distance",
         title="Distance to Coast and Water (GSHHG)",
         description="Distance in meters to the coast (measured on land only), or to the nearest coast, river or lake. Derived from World Vector Shorelines, with rivers and lakes from World Data Bank 2.",
         dim="Feature", members=[
             ("distance_to_coast/raster_ingest.json", "Coast", None),
             ("distance_to_water/raster_ingest.json", "Coast, rivers and lakes", None)]),
    dict(out="gebco2026/group_ingest.json", name="gebco2026_terrain",
         title="Terrain - GEBCO 2026",
         description="Elevation (m) and slope (degrees) from the GEBCO_2026 grid at 15 arc-seconds (~450 m), including ocean bathymetry.",
         dim="Variable", members=[
             ("gebco2026/gebco2026_elevation_raster_ingest.json", "Elevation", "Physical Elevation (GEBCO 2026)"),
             ("gebco2026/gebco2026_slope_raster_ingest.json", "Slope", "Ground Slope (GEBCO 2026)")]),
    dict(out="srtm/group_ingest.json", name="srtm_terrain_500m",
         title="Terrain - SRTM 500m",
         description="Elevation (m) and slope (degrees) from SRTM v4.1 (CGIAR-CSI) at 500 m.",
         dim="Variable", members=[
             ("srtm/srtm_elevation_500m_raster_ingest.json", "Elevation", "Physical Elevation (SRTM 500m)"),
             ("srtm/srtm_slope_500m_raster_ingest.json", "Slope", "Ground Slope (SRTM 500m)")]),
]

PER_MEMBER = ("name", "title", "short_name")
MISSING = object()


def build(root: Path, spec: dict) -> None:
    loaded = []
    for rel, value, title in spec["members"]:
        d = json.loads((root / rel).read_text())
        d.update(spec.get("override", {}))
        if title:
            d["title"] = title
        loaded.append((d, value))
    first = loaded[0][0]
    defaults = {
        k: v for k, v in first.items()
        if k not in PER_MEMBER and all(d.get(k, MISSING) == v for d, _ in loaded)
    }
    members = []
    for d, value in loaded:
        member = {"name": d["name"]}
        member.update({k: v for k, v in d.items() if k != "name" and k not in defaults})
        member["dimensions"] = {spec["dim"]: value}
        members.append(member)
    group = {"name": spec["name"], "title": spec["title"], "description": spec["description"],
             "order": {spec["dim"]: [value for _, value in loaded]}}
    if spec.get("citation"):
        group["citation"] = spec["citation"]
    data = {"type": "dataset_group", "group": group, "defaults": defaults, "members": members}
    (root / spec["out"]).write_text(json.dumps(data, indent=4, ensure_ascii=False) + "\n")
    for rel, _, _ in spec["members"]:
        (root / rel).unlink()


if __name__ == "__main__":
    root = Path(sys.argv[1]) / "datasets"
    for spec in GROUPS:
        build(root, spec)
        print("wrote", spec["out"])
```

- [ ] **Step 3: Write `$SCRATCH/check_groups.py`** (run inside GeoQuery's Django shell)

```python
"""Check the group JSONs expand under GeoQuery's rules and that each member
matches the standalone JSON it replaces (from git HEAD), apart from planned
title and citation changes and the added other.group."""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.environ["SCRATCH"])
from build_groups import GROUPS  # noqa: E402

from datasets.ingest import expand_dataset_group  # noqa: E402

geo = os.environ["GEO"]
for spec in GROUPS:
    with open(f"{geo}/datasets/{spec['out']}") as f:
        members = {m["name"]: m for m in expand_dataset_group(json.load(f))}
    for rel, value, title in spec["members"]:
        orig = json.loads(subprocess.check_output(["git", "-C", geo, "show", f"HEAD:datasets/{rel}"]))
        member = members.pop(orig["name"])
        for key, want in orig.items():
            if key == "title" and title:
                want = title
            want = spec.get("override", {}).get(key, want)
            got = member.get(key)
            if key == "other":
                got = {k: v for k, v in got.items() if k != "group"}
            assert got == want, (orig["name"], key, got, want)
        assert member["other"]["group"]["dimensions"] == {spec["dim"]: value}, member["name"]
        assert member["other"]["group"].get("citation") == spec.get("citation"), member["name"]
    assert not members, f"unexpected members: {sorted(members)}"
    print("ok", spec["out"])
```

- [ ] **Step 4: Build, then check**

```bash
python3 -I /tmp/claude-1000/s/197846977228/scratchpad/groups/build_groups.py /home/userx/git/geo-datasets/.worktrees/group-more-datasets
cd /home/userx/work/geoquery/geoquery-update/.worktrees/group-metadata/backend && env DJANGO_SECRET_KEY=test-only-key DEBUG=True GEO=/home/userx/git/geo-datasets/.worktrees/group-more-datasets SCRATCH=/tmp/claude-1000/s/197846977228/scratchpad/groups uv run python manage.py shell < /tmp/claude-1000/s/197846977228/scratchpad/groups/check_groups.py
```

(`-I` isolates Python; the script imports only the standard library.)
Expected: nine `wrote …` lines, then nine `ok …` lines.

- If the check fails with `members have different citations` or `… differs between members`, the spec's premise for that group is wrong. Stop and report the group and field rather than editing data.

- [ ] **Step 5: Update `docs/ingest_command_helper.md`**

Write `$SCRATCH/update_helper.py`:

```python
"""Swap the ingest helper's rows for deleted standalone JSONs for rows for the
group JSONs, each inserted after the last row that sorts before it."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from build_groups import GROUPS  # noqa: E402

RAW = "https://raw.githubusercontent.com/aiddata/geo-datasets/refs/heads/master/"
path = Path(sys.argv[1]) / "docs/ingest_command_helper.md"
lines = path.read_text().splitlines()
deleted = {f"datasets/{rel}" for spec in GROUPS for rel, _, _ in spec["members"]}
lines = [l for l in lines if not any(f"[{d}]" in l for d in deleted)]


def key(line):
    cells = [c.strip() for c in line.split("|")[1:3]]
    return (cells[0], re.search(r"\[([^\]]+)\]", cells[1]).group(1))


for spec in GROUPS:
    target = f"datasets/{spec['out']}"
    new = f"| {target.split('/')[1]} | [{target}]({RAW}{target}) | `uv run manage.py ingest_dataset {RAW}{target}` |"
    rows = [i for i, l in enumerate(lines) if "](https://raw" in l]
    before = [i for i in rows if key(lines[i]) < key(new)]
    lines.insert((before[-1] if before else rows[0] - 1) + 1, new)
path.write_text("\n".join(lines) + "\n")
```

Run: `python3 -I /tmp/claude-1000/s/197846977228/scratchpad/groups/update_helper.py /home/userx/git/geo-datasets/.worktrees/group-more-datasets && git -C /home/userx/git/geo-datasets/.worktrees/group-more-datasets diff --stat docs/ingest_command_helper.md`
Expected: 9 insertions, and deletions equal to the number of helper rows that linked deleted files (expected 17). Sentinel-5P yearly had no rows.

`-I` drops the script's directory from `sys.path`, so the explicit `sys.path.insert` above is what lets it import `build_groups`.

- [ ] **Step 6: Update `datasets/globalwindatlas/README.md`**

Replace lines 7–8:

```
- **Wind Speed** (`ws_raster_ingest.json`) — wind speed potential at 50m, m/s
- **Power Density** (`pd_raster_ingest.json`) — wind power density potential
```

with

```
- **Wind Speed** — wind speed potential at 50m, m/s
- **Power Density** — wind power density potential, W/m²

Both are ingested together as one GeoQuery dataset group (`group_ingest.json`, dimension "Variable").
```

Append to both `datasets/distance_to_coast/README.md` and `datasets/distance_to_water/README.md` (after the "## Reference" section):

```
## GeoQuery ingest

Distance to coast and distance to water are ingested together as one GeoQuery dataset group, `datasets/distance_to_coast/gshhg_group_ingest.json` (dimension "Feature": Coast; Coast, rivers and lakes).
```

- [ ] **Step 7: Review the change set**

Run: `git -C /home/userx/git/geo-datasets/.worktrees/group-more-datasets status --short`
Expected: 9 `??` group JSONs, 21 ` D` standalone JSONs, and ` M` for `docs/ingest_command_helper.md` and the three READMEs (globalwindatlas, distance_to_coast, distance_to_water).

Run: `grep -rn "ws_raster_ingest\|pd_raster_ingest\|adm0_ingest\|monthly_pre_raster_ingest" /home/userx/git/geo-datasets/.worktrees/group-more-datasets --include=*.md --include=*.py --include=*.toml | grep -v superpowers`
Expected: no output, apart from historical rows in `docs/ingest-path-reconciliation-tracker.md`, which are left as they are.

- [ ] **Step 8: Leave uncommitted.**

---

### Task 6: Full verification and handoff

**Goal:** Every test suite touched passes, and the user gets a summary of what's ready and the commands they would run.

**Files:** none modified.

**Acceptance Criteria:**
- [ ] `datasets.tests.test_groups` passes in Docker (output captured).
- [ ] `datasets` app tests pass in Docker, or failures are shown to predate this branch by running them on `origin/main`.
- [ ] `bun test` and `bun run check` are no worse than the Task 4 baseline.
- [ ] `check_groups.py` prints nine `ok` lines.
- [ ] Docker stack stopped (`sudo docker compose down` from `$GQ`).

**Verify:** `cd $GQ && sudo docker compose exec -T backend uv run python manage.py test datasets -v 1 2>&1 | tail -5` → `OK`

**Steps:**

- [ ] **Step 1:** Run `sudo docker compose exec -T backend uv run python manage.py test datasets -v 1 2>&1 | tail -5` from `$GQ`. Expected `OK`. On failures, run the failing tests on a clean `origin/main` checkout to tell new failures from old ones.
- [ ] **Step 2:** Run `cd $GQ/frontend && bun test 2>&1 | tail -4 && bun run check 2>&1 | tail -3`. Compare with the Task 4 baseline.
- [ ] **Step 3:** Re-run the Task 5 check command. Expect nine `ok` lines.
- [ ] **Step 4:** Run `cd $GQ && sudo docker compose down`.
- [ ] **Step 5:** Report to the user, without committing anything:
  - **GeoQuery:** files changed on `group-varying-metadata`; suggested commit message; that it needs a PR, then a merge with a deploy marker (ask which version).
  - **geo-datasets:** files on `group-more-datasets`; suggested commit message; that it goes to master after the GeoQuery deploy.
  - **Prod (user runs, after the deploy):** for each member, first check `other` with a read-only query. A metadata-only ingest replaces `other`, so any key beyond `resolution` must be added to the group JSON. Then run, in the `geoquery-import` pod, for each of the nine files:
    `uv run manage.py ingest_dataset https://raw.githubusercontent.com/aiddata/geo-datasets/refs/heads/master/datasets/<file> --metadata-only`
