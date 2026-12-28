"""Rules R1-R8 of docs/data-model.md, each on a tiny synthetic world of snapshots."""
import hashlib
import json
import re
from pathlib import Path

import duckdb
import pytest

from model import build, report, rules
from model_helpers import at, build as run, check_script, one, q, row, write_snapshot

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def raw(tmp_path):
    return tmp_path / "raw"


# R1 time conversion ---------------------------------------------------------

def test_winter_and_summer_offsets(raw):
    write_snapshot(raw, at(6), [row(flight_no="1", sched_local="2026-10-29T12:00:00"),
                                row(flight_no="2", sched_local="2026-07-01T12:00:00")])
    con = run(raw)
    got = {r["flight_no"]: r for r in q(con, "SELECT * FROM rows")}
    assert str(got["1"]["sched_utc"]) == "2026-10-29 10:00:00"
    assert str(got["2"]["sched_utc"]) == "2026-07-01 09:00:00"
    assert not any(r["sched_ambiguous"] or r["sched_nonexistent"] for r in got.values())


def test_fall_back_hour_takes_earlier_instant_and_is_flagged(raw):
    write_snapshot(raw, at(6), [row(flight_no="1", sched_local="2026-10-25T01:30:00"),
                                row(flight_no="2", sched_local="2026-10-25T00:30:00"),
                                row(flight_no="3", sched_local="2026-10-25T02:30:00")])
    got = {r["flight_no"]: r for r in q(run(raw), "SELECT * FROM rows")}
    assert str(got["1"]["sched_utc"]) == "2026-10-24 22:30:00" and got["1"]["sched_ambiguous"]
    assert str(got["2"]["sched_utc"]) == "2026-10-24 21:30:00" and not got["2"]["sched_ambiguous"]
    assert str(got["3"]["sched_utc"]) == "2026-10-25 00:30:00" and not got["3"]["sched_ambiguous"]
    assert got["1"]["est_ambiguous"]  # est defaulted to the same wall-clock


def test_spring_gap_shifts_forward_and_is_flagged(raw):
    write_snapshot(raw, at(6), [row(flight_no="1", sched_local="2026-03-27T02:30:00"),
                                row(flight_no="2", sched_local="2026-03-27T01:30:00"),
                                row(flight_no="3", sched_local="2026-03-27T03:30:00")])
    got = {r["flight_no"]: r for r in q(run(raw), "SELECT * FROM rows")}
    assert str(got["1"]["sched_utc"]) == "2026-03-27 00:30:00" and got["1"]["sched_nonexistent"]
    assert str(got["2"]["sched_utc"]) == "2026-03-26 23:30:00" and not got["2"]["sched_nonexistent"]
    assert str(got["3"]["sched_utc"]) == "2026-03-27 00:30:00" and not got["3"]["sched_nonexistent"]


def test_empty_or_bad_times_are_null_and_counted(raw):
    write_snapshot(raw, at(6), [row(flight_no="1", est_local=""), row(flight_no="2", sched_local="garbage", est_local="2026-10-28T10:00:00")])
    con = run(raw)
    got = {r["flight_no"]: r for r in q(con, "SELECT * FROM rows")}
    assert got["1"]["est_utc"] is None and got["1"]["est_ambiguous"] is None
    assert got["2"]["sched_utc"] is None
    snap = one(con, "SELECT * FROM snapshots")
    assert (snap["missing_est"], snap["unparsed_sched"]) == (1, 1)


# R2 duplicates --------------------------------------------------------------

def test_exact_duplicates_collapse_and_are_counted(raw):
    write_snapshot(raw, at(6), [row(), row()])
    con = run(raw)
    snap = one(con, "SELECT * FROM snapshots")
    assert (snap["rows_raw"], snap["rows"], snap["duplicate_rows"], snap["key_conflicts"]) == (2, 1, 1, 0)
    assert one(con, "SELECT count(*) n FROM observations")["n"] == 1
    assert one(con, "SELECT count(*) n FROM flights")["n"] == 1


def test_same_board_stored_twice_counts_once(raw):
    write_snapshot(raw, at(6), [row()], sha="a" * 12)
    write_snapshot(raw, at(6, 2), [row()], sha="a" * 12)
    write_snapshot(raw, at(6, 4), [row()], sha="a" * 12)
    write_snapshot(raw, at(6, 15), [row(status="DELAYED")], sha="b" * 12)
    con = run(raw)
    snaps = q(con, "SELECT * FROM snapshots ORDER BY snap_rn")
    assert [(s["snap_rn"], s["identical_repeats"], s["gap_before_s"]) for s in snaps] == [(1, 2, None), (2, 0, 900)]
    f = one(con, "SELECT * FROM flights")
    assert (f["snapshots_seen"], f["observations"], f["last_seen_at"]) == (2, 2, at(6, 15))


def test_incomplete_multi_page_snapshot_is_dropped(raw):
    write_snapshot(raw, at(6), [row(flight_no=str(n)) for n in range(5)], pages=2)
    sid = write_snapshot(raw, at(6, 15), [row(flight_no=str(n)) for n in range(5)], pages=2)
    (raw / f"date=2026-10-27/{sid.split('/')[1]}" / "page-001.json.gz").unlink()  # the store was interrupted
    write_snapshot(raw, at(6, 30), [row(flight_no=str(n)) for n in range(5)], pages=2)
    con = run(raw)
    assert [s["snap_rn"] for s in q(con, "SELECT * FROM snapshots ORDER BY snap_rn")] == [1, 2]
    assert one(con, "SELECT count(*) n FROM snapshot_runs WHERE incomplete")["n"] == 1
    assert one(con, "SELECT max(snapshots_seen) n FROM flights")["n"] == 2
    out = raw.parent / "model"
    assert build.main(["--raw", str(raw), "--out", str(out)]) == 0
    assert "Snapshots dropped: 1 incomplete" in report.report(out)


def test_snapshot_without_a_declared_total_is_refused(raw):
    write_snapshot(raw, at(6), [row()])
    path = next(raw.rglob("page-000.json.gz"))
    import gzip, json
    doc = json.loads(gzip.decompress(path.read_bytes()))
    del doc["result"]["total"]
    path.write_bytes(gzip.compress(json.dumps(doc).encode()))
    with pytest.raises(ValueError, match="no result.total"):
        run(raw)


def test_key_conflict_keeps_lowest_id_and_is_counted(raw):
    write_snapshot(raw, at(6), [row(status="DELAYED", _id=7), row(status="ON TIME", _id=3)])
    con = run(raw)
    snap = one(con, "SELECT * FROM snapshots")
    assert (snap["rows"], snap["duplicate_rows"], snap["key_conflicts"]) == (1, 0, 1)
    assert one(con, "SELECT status FROM rows")["status"] == "ON TIME"


# R3 change detection --------------------------------------------------------

def test_unchanged_appearances_emit_no_observation(raw):
    for t in (at(6), at(6, 15), at(6, 30)):
        write_snapshot(raw, t, [row()])
    con = run(raw)
    assert [o["change_kind"] for o in q(con, "SELECT * FROM observations")] == ["first"]
    f = one(con, "SELECT * FROM flights")
    assert (f["snapshots_seen"], f["observations"]) == (3, 1)
    assert f["first_seen_at"] == at(6) and f["last_seen_at"] == at(6, 30)


def test_changes_emit_observation_naming_changed_fields(raw):
    write_snapshot(raw, at(6), [row()])
    write_snapshot(raw, at(6, 15), [row(est_local="2026-10-28T10:30:00", status="DELAYED", status_he="מאחרת")])
    write_snapshot(raw, at(6, 30), [row(est_local="2026-10-28T10:30:00", status="DELAYED", status_he="מאחרת", counters="6-9")])
    obs = q(run(raw), "SELECT * FROM observations ORDER BY snap_rn")
    assert [o["change_kind"] for o in obs] == ["first", "change", "change"]
    assert obs[0]["changed_fields"] == []
    assert obs[1]["changed_fields"] == ["est_local", "status", "status_he"]
    assert obs[1]["prev_observed_at"] == at(6) and obs[2]["prev_observed_at"] == at(6, 15)
    assert obs[2]["changed_fields"] == ["counters"]
    assert str(obs[1]["est_utc"]) == "2026-10-28 08:30:00"


# R3 in 16 groups of flights ---------------------------------------------------
# build_observations runs its statement on one group of flights at a time, by the first character of flight_id.

HEX = "0123456789abcdef"


def forty_flights(raw):
    """The model of three boards listing LY 1 to LY 40. On the second and third, LY 1 is retimed three hours later and
    LY 2 is delayed; the rest never change. The ids are md5s of these fields, so which group a flight falls in is fixed
    by them: each test asserts what it needs of that."""
    first = {n: row(flight_no=str(n)) for n in range(1, 41)}
    then = first | {1: row(flight_no="1", sched_local="2026-10-28T13:00:00"), 2: row(flight_no="2", status="DELAYED")}
    for when, board in ((at(6), first), (at(6, 15), then), (at(6, 30), then)):
        write_snapshot(raw, when, list(board.values()))
    return run(raw)


def test_the_groups_give_the_tagged_statements_rows_in_its_order(raw):
    con = forty_flights(raw)

    def built_by(module) -> tuple[list, list]:
        module.build_observations(con)
        return (con.execute("DESCRIBE observations").fetchall(), con.execute("SELECT * FROM observations").fetchall())

    now, tagged = built_by(rules), built_by(check_script().tagged_rules())
    # What the archive holds, read from the key map, the rows and the tagged statement's table, which now stands.
    keys = q(con, "SELECT flight_id, list(key_id) AS keys FROM keymap GROUP BY flight_id")
    assert {f["flight_id"][0] for f in keys} == set(HEX)
    assert [len({key[0] for key in f["keys"]}) for f in keys if len(f["keys"]) > 1] == [2]
    assert one(con, "SELECT count(*) n FROM observations WHERE change_kind = 'change'")["n"] == 1
    assert one(con, "SELECT (SELECT count(*) FROM rows) - (SELECT count(*) FROM observations) AS unchanged")["unchanged"] > 0
    assert now == tagged


def test_a_retimed_flight_with_keys_in_two_groups_keeps_its_history(raw):
    obs = q(forty_flights(raw), "SELECT * FROM observations WHERE flight_no = '1' ORDER BY snap_rn")
    assert obs[0]["key_id"][0] != obs[1]["key_id"][0]
    assert [(o["change_kind"], o["prev_observed_at"], o["changed_fields"]) for o in obs] == [
        ("first", None, []), ("retime", at(6), ["sched_local", "est_local"])]
    assert obs[0]["flight_id"] == obs[1]["flight_id"]


def test_every_flight_id_falls_in_exactly_one_group(raw):
    # The ids a group starts at, the last ids of each group, and ids no md5 gives: below '0', between '9' and 'a', above 'f'.
    ids = [*HEX, *(c + "f" * 31 for c in HEX), "", " ", "/", "A", "g", "~", "é"]
    write_snapshot(raw, at(6), [row(flight_no=str(n)) for n in range(len(ids))])
    con = run(raw)
    keys = [k["key_id"] for k in q(con, "SELECT key_id FROM keymap")]
    for flight_id, key_id in zip(ids, keys, strict=True):
        con.execute("UPDATE keymap SET flight_id = ? WHERE key_id = ?", [flight_id, key_id])
    rules.build_observations(con)
    assert [o["flight_id"] for o in q(con, "SELECT flight_id FROM observations")] == sorted(ids)


class Recorded:
    """A DuckDB connection that keeps each statement writing `observations`, with the first characters of the flight
    ids the table holds after it."""

    def __init__(self, con):
        self.con, self.writes = con, []

    def __getattr__(self, name):
        return getattr(self.con, name)

    def execute(self, sql, *args):
        result = self.con.execute(sql, *args)
        if re.search(r"\b(TABLE|INTO) observations\b", sql):
            held = self.con.cursor().execute("SELECT DISTINCT flight_id[1] FROM observations").fetchall()
            self.writes.append((sql, {c for c, in held}))
        return result


def test_the_build_runs_sixteen_groups_one_after_the_other(raw, monkeypatch):
    """One statement over every flight gives the right rows too, but sorts the whole history at once."""
    connect = rules.connect
    monkeypatch.setattr(rules, "connect", lambda: Recorded(connect()))
    writes = forty_flights(raw).writes
    assert len(writes) == 16
    # The statements are one text, so what follows its first line differs only in the filter.
    assert len({sql.split("WITH seq AS", 1)[1] for sql, _ in writes}) == 16
    assert [held for _, held in writes] == [set(HEX[:n]) for n in range(1, 17)]


# R4 retime linking ----------------------------------------------------------

def test_retime_links_new_time_in_next_snapshot(raw):
    write_snapshot(raw, at(6), [row()])
    write_snapshot(raw, at(6, 15), [row(sched_local="2026-10-28T13:00:00")])
    con = run(raw)
    f = one(con, "SELECT * FROM flights")
    assert f["retimes"] == 1 and len(f["key_ids"]) == 2
    assert str(f["sched_local_first"]) == "2026-10-28 10:00:00" and str(f["sched_local_final"]) == "2026-10-28 13:00:00"
    obs = q(con, "SELECT * FROM observations ORDER BY snap_rn")
    assert [o["change_kind"] for o in obs] == ["first", "retime"]
    assert "sched_local" in obs[1]["changed_fields"]
    assert obs[1]["flight_id"] == obs[0]["flight_id"] and obs[1]["key_id"] != obs[0]["key_id"]


@pytest.mark.parametrize("new_time, flights", [("2026-10-28T22:00:00", 1), ("2026-10-28T22:01:00", 2),
                                               ("2026-10-27T22:00:00", 1), ("2026-10-29T10:00:00", 2),
                                               ("2026-10-27T10:00:00", 2)])
def test_retime_window_is_twelve_hours(raw, new_time, flights):
    write_snapshot(raw, at(6), [row()])
    write_snapshot(raw, at(6, 15), [row(sched_local=new_time)])
    assert one(run(raw), "SELECT count(*) n FROM flights")["n"] == flights


@pytest.mark.parametrize("old_status, new_status, flights", [
    ("DEPARTED", "ON TIME", 2), ("CANCELED", "ON TIME", 2), ("LANDED", "NOT FINAL", 2),
    ("ON TIME", "DEPARTED", 2), ("ON TIME", "ON TIME", 1), ("DELAYED", "NOT FINAL", 1)])
def test_retime_needs_non_terminal_status_on_both_sides(raw, old_status, new_status, flights):
    write_snapshot(raw, at(6), [row(status=old_status)])
    write_snapshot(raw, at(6, 15), [row(sched_local="2026-10-28T13:00:00", status=new_status)])
    assert one(run(raw), "SELECT count(*) n FROM flights")["n"] == flights


def test_retime_needs_the_very_next_snapshot(raw):
    write_snapshot(raw, at(6), [row()])
    write_snapshot(raw, at(6, 15), [row(flight_no="999")])
    write_snapshot(raw, at(6, 30), [row(flight_no="999"), row(sched_local="2026-10-28T13:00:00")])
    assert one(run(raw), "SELECT count(*) n FROM flights WHERE flight_no = '001'")["n"] == 2


def test_retime_does_not_cross_a_collection_gap(raw):
    write_snapshot(raw, at(6), [row()])
    write_snapshot(raw, at(8), [row(sched_local="2026-10-28T13:00:00")])
    con = run(raw)
    assert one(con, "SELECT count(*) n FROM flights")["n"] == 2
    assert one(con, "SELECT outcome FROM flights WHERE sched_local_final = '2026-10-28 10:00:00'")["outcome"] == "gap"


def test_retime_tie_stays_unlinked_and_nearest_wins(raw):
    write_snapshot(raw, at(6), [row(flight_no="1"), row(flight_no="2")])
    write_snapshot(raw, at(6, 15), [row(flight_no="1", sched_local="2026-10-28T08:00:00"),
                                    row(flight_no="1", sched_local="2026-10-28T12:00:00"),
                                    row(flight_no="2", sched_local="2026-10-28T09:00:00"),
                                    row(flight_no="2", sched_local="2026-10-28T13:00:00")])
    con = run(raw)
    assert one(con, "SELECT count(*) n FROM flights WHERE flight_no = '1'")["n"] == 3
    two = q(con, "SELECT retimes, sched_local_final::VARCHAR t FROM flights WHERE flight_no = '2' ORDER BY t")
    assert two == [{"retimes": 1, "t": "2026-10-28 09:00:00"}, {"retimes": 0, "t": "2026-10-28 13:00:00"}]


def test_retime_after_the_old_key_was_seen_several_times(raw):
    write_snapshot(raw, at(6), [row()])
    write_snapshot(raw, at(6, 15), [row()])
    write_snapshot(raw, at(6, 30), [row(sched_local="2026-10-28T13:00:00")])
    f = one(run(raw), "SELECT * FROM flights")
    assert f["retimes"] == 1 and f["snapshots_seen"] == 3


def test_old_key_is_judged_by_its_last_status(raw):
    write_snapshot(raw, at(6), [row(status="ON TIME")])
    write_snapshot(raw, at(6, 15), [row(status="DEPARTED")])
    write_snapshot(raw, at(6, 30), [row(sched_local="2026-10-28T13:00:00")])
    assert one(run(raw), "SELECT count(*) n FROM flights")["n"] == 2


def test_two_old_keys_one_new_key_links_only_the_nearest(raw):
    write_snapshot(raw, at(6), [row(sched_local="2026-10-28T08:00:00"), row(sched_local="2026-10-28T10:00:00")])
    write_snapshot(raw, at(6, 15), [row(sched_local="2026-10-28T11:00:00")])
    con = run(raw)
    got = {str(f["sched_local_first"]): f for f in q(con, "SELECT * FROM flights")}
    assert set(got) == {"2026-10-28 08:00:00", "2026-10-28 10:00:00"}
    assert got["2026-10-28 10:00:00"]["retimes"] == 1 and got["2026-10-28 08:00:00"]["retimes"] == 0
    assert one(con, "SELECT count(*) n FROM keymap")["n"] == 3


def test_retime_chain_of_three(raw):
    write_snapshot(raw, at(6), [row()])
    write_snapshot(raw, at(6, 15), [row(sched_local="2026-10-28T11:00:00")])
    write_snapshot(raw, at(6, 30), [row(sched_local="2026-10-28T12:00:00")])
    f = one(run(raw), "SELECT * FROM flights")
    assert f["retimes"] == 2 and str(f["sched_local_final"]) == "2026-10-28 12:00:00"


# R5/R6 codeshares -----------------------------------------------------------

def test_codeshare_group_and_operator_guess(raw):
    write_snapshot(raw, at(6), [row(airline="EY", flight_no="607", counters="12-21"),
                                row(airline="LY", flight_no="9614", counters="12-21"),
                                row(airline="W4", flight_no="6406", airport="MXP", counters="318-327")])
    got = {r["airline"]: r for r in q(run(raw), "SELECT * FROM flights")}
    assert got["EY"]["codeshare_group_id"] == got["LY"]["codeshare_group_id"] != got["W4"]["codeshare_group_id"]
    assert got["LY"]["codeshare_size"] == 2 and got["W4"]["codeshare_size"] == 1
    assert (got["LY"]["operating_airline"], got["LY"]["operating_flight_no"], got["LY"]["operating_is_guess"]) == ("EY", "607", True)
    assert (got["W4"]["operating_airline"], got["W4"]["operating_flight_no"], got["W4"]["operating_is_guess"]) == ("W4", "6406", False)
    assert got["LY"]["codeshare_basis"] == "counters"


def test_estimated_time_splits_same_slot_flights(raw):
    write_snapshot(raw, at(6), [row(airline="EY", flight_no="596", est_local="2026-10-28T10:18:00", counters="12-21"),
                                row(airline="LY", flight_no="9606", est_local="2026-10-28T10:18:00", counters="12-21"),
                                row(airline="EY", flight_no="610", est_local="2026-10-28T11:24:00", counters="12-21"),
                                row(airline="LY", flight_no="9613", est_local="2026-10-28T11:24:00", counters="12-21")])
    got = {r["flight_no"]: r for r in q(run(raw), "SELECT * FROM flights")}
    assert got["596"]["codeshare_group_id"] == got["9606"]["codeshare_group_id"]
    assert got["610"]["codeshare_group_id"] == got["9613"]["codeshare_group_id"]
    assert got["596"]["codeshare_group_id"] != got["610"]["codeshare_group_id"]
    assert all(r["codeshare_size"] == 2 for r in got.values())


def test_terminal_splits_a_codeshare_group(raw):
    write_snapshot(raw, at(6), [row(airline="EY", flight_no="607", terminal=3), row(airline="LY", flight_no="9614", terminal=1)])
    assert {r["codeshare_size"] for r in q(run(raw), "SELECT * FROM flights")} == {1}


@pytest.mark.parametrize("other, size", [({}, 2), ({"direction": "A"}, 1), ({"sched_local": "2026-10-28T10:05:00"}, 1)],
                         ids=["alike", "direction", "scheduled time"])
def test_direction_and_scheduled_time_each_split_a_codeshare_group(raw, other, size):
    """Two flights on one board, alike in every field of the group key, their estimate too, or differing in one."""
    est = "2026-10-28T10:30:00"
    write_snapshot(raw, at(6), [row(airline="EY", flight_no="607", est_local=est), row(airline="LY", flight_no="9614", est_local=est, **other)])
    assert [r["codeshare_size"] for r in q(run(raw), "SELECT * FROM flights")] == [size, size]


def test_operator_tie_breaks_on_airline_code(raw):
    write_snapshot(raw, at(6), [row(airline="BB", flight_no="607"), row(airline="AA", flight_no="607")])
    assert {r["operating_airline"] for r in q(run(raw), "SELECT * FROM flights")} == {"AA"}


def test_arrivals_group_on_time_only(raw):
    write_snapshot(raw, at(6), [row(airline="EY", flight_no="607", direction="A", counters="", zone="", status="NOT FINAL"),
                                row(airline="LY", flight_no="9614", direction="A", counters="", zone="", status="NOT FINAL")])
    got = q(run(raw), "SELECT * FROM flights")
    assert {r["codeshare_basis"] for r in got} == {"time-only"} and {r["codeshare_size"] for r in got} == {2}


@pytest.mark.parametrize("numbers, winner", [(("0115A", "9614"), "0115A"), (("008", "7431"), "008"), (("300", "299"), "299"), (("1000", "999"), "999")])
def test_operator_guess_uses_numeric_part(raw, numbers, winner):
    write_snapshot(raw, at(6), [row(airline="AA", flight_no=numbers[0]), row(airline="BB", flight_no=numbers[1])])
    assert {r["operating_flight_no"] for r in q(run(raw), "SELECT * FROM flights")} == {winner}


def test_codeshare_group_is_taken_at_last_appearance(raw):
    write_snapshot(raw, at(6), [row()])
    write_snapshot(raw, at(6, 15), [row(), row(airline="W4", flight_no="6406")])
    got = q(run(raw), "SELECT * FROM flights")
    assert {r["codeshare_size"] for r in got} == {2} and len({r["codeshare_group_id"] for r in got}) == 1


def test_codeshare_group_holds_partners_last_seen_elsewhere(raw):
    pair = dict(counters="12-21")
    for t in (at(6), at(6, 15), at(6, 30)):
        rows = [row(airline="EY", flight_no="607", **pair), row(airline="LY", flight_no="9614", **pair)]
        if t == at(6, 15):
            rows.append(row(airline="W4", flight_no="6406", **pair))
        write_snapshot(raw, t, rows)
    con = run(raw)
    got = {r["flight_no"]: r for r in q(con, "SELECT * FROM flights")}
    ey, w4, ly = got["607"], got["6406"], got["9614"]
    assert ey["codeshare_size"] == ly["codeshare_size"] == 2
    assert ey["codeshare_group_id"] == ly["codeshare_group_id"]
    assert (ey["operating_flight_no"], ey["operating_is_guess"]) == ("607", True)
    assert w4["codeshare_size"] == 3 and (w4["operating_flight_no"], w4["operating_is_guess"]) == ("607", True)
    assert w4["codeshare_group_id"] != ey["codeshare_group_id"]
    ids = [x["flight_id"] for x in (ey, w4, ly)]
    assert w4["codeshare_group_id"] == hashlib.md5("|".join(ids).encode()).hexdigest()
    assert one(con, "SELECT count(*) AS n FROM codeshares")["n"] == 3


def flights_by(module, con, table: str) -> tuple[list, list]:
    """`table` as module.build_flights makes it on con, `codeshares` or `flights`: its columns with their types, and
    its rows."""
    module.build_flights(con)
    return (con.execute(f"DESCRIBE {table}").fetchall(), con.execute(f"SELECT * FROM {table} ORDER BY flight_id").fetchall())


def test_the_codeshares_are_the_tagged_statements(raw):
    """tests/test_model_tagged.py compares flights; this one compares the table flights reads, on one connection."""
    ey, ly, w4 = (dict(airline=airline, flight_no=flight_no, counters="12-21")
                  for airline, flight_no in (("EY", "607"), ("LY", "9614"), ("W4", "6406")))
    lh, af = dict(airline="LH", flight_no="681", airport="MUC"), dict(airline="AF", flight_no="950", airport="ATH")
    iz = dict(airline="IZ", flight_no="200", airport="ATH")
    write_snapshot(raw, at(6), [row(**ey), row(**ly, terminal=1), row(**lh), row(**af), row(**iz, sched_local="2026-10-28T08:00:00")])
    write_snapshot(raw, at(6, 15), [row(**f) for f in (ey, ly, w4, lh, af, iz)])
    write_snapshot(raw, at(6, 30), [row(**f) for f in (ey, ly, lh, af, iz)])
    con = run(raw)
    now, tagged = (flights_by(module, con, "codeshares") for module in (rules, check_script().tagged_rules()))
    # What the archive holds, read from the boards, the key map and the tagged statement's table, which now stands.
    got = {f["airline"]: f for f in q(con, """
        SELECT any_value(r.airline) AS airline, count(DISTINCT k.key_id) AS keys, max(s.snap_rn) AS last_board,
               list(r.terminal ORDER BY s.snap_rn) AS terminals, any_value(c.codeshare_size) AS size, any_value(c.codeshare_group_id) AS grp
        FROM rows r JOIN keymap k USING (key_id) JOIN snapshots s USING (snapshot_id) JOIN codeshares c USING (flight_id)
        GROUP BY flight_id""")}
    assert {airline: f["size"] for airline, f in got.items()} == {"EY": 2, "LY": 2, "W4": 3, "LH": 1, "AF": 2, "IZ": 2}
    assert got["EY"]["grp"] == got["LY"]["grp"] and got["AF"]["grp"] == got["IZ"]["grp"]
    # W4's group is on the second board, and its two partners were last seen on the third.
    assert {airline: f["last_board"] for airline, f in got.items()} == {"EY": 3, "LY": 3, "W4": 2, "LH": 3, "AF": 3, "IZ": 3}
    assert (got["EY"]["terminals"], got["LY"]["terminals"]) == ([3, 3, 3], [1, 3, 3])  # apart on the first board
    assert {airline for airline, f in got.items() if f["keys"] == 2} == {"IZ"}  # retimed into AF's group
    assert now == tagged


def test_codeshare_basis_rests_on_the_last_counters_that_are_not_null(raw):
    """The group key takes the last sighting's own counters, NULL as empty: both flights end in one group."""
    write_snapshot(raw, at(6), [row(flight_no="1"), row(flight_no="2")])
    write_snapshot(raw, at(6, 15), [row(flight_no="1", counters=None), row(flight_no="2", counters="")])
    con = run(raw)
    assert con.execute("SELECT flight_no, counters FROM rows ORDER BY fetched_at, flight_no").fetchall() == [
        ("1", "1-5"), ("2", "1-5"), ("1", None), ("2", "")]
    got = q(con, "SELECT flight_no, codeshare_basis, codeshare_size FROM flights ORDER BY flight_no")
    assert [tuple(f.values()) for f in got] == [("1", "counters", 2), ("2", "time-only", 2)]


def test_the_flights_are_the_tagged_statements_with_a_flight_in_every_group(raw):
    """Each flight's boards are counted one group of flights at a time, the groups build_observations uses."""
    con = forty_flights(raw)
    now, tagged = (flights_by(module, con, "flights") for module in (rules, check_script().tagged_rules()))
    # What the archive holds, read from the key map and the tagged statement's table, which now stands.
    keys = q(con, "SELECT flight_id, list(key_id) AS keys FROM keymap GROUP BY flight_id")
    assert {f["flight_id"][0] for f in keys} == set(HEX)
    assert [len({key[0] for key in f["keys"]}) for f in keys if len(f["keys"]) > 1] == [2]
    assert one(con, "SELECT snapshots_seen FROM flights WHERE retimes = 1")["snapshots_seen"] == 3
    assert now == tagged


# No step holds the whole history at once ---------------------------------------
# A step that does gives the right rows too, and fills the nightly function's disk with temporary files. So each step
# runs on a long made-up history, in little memory and with no room for temporary files, where the tagged one cannot.

@pytest.fixture(scope="module")
def long_history(tmp_path_factory):
    """A connection, with the build's own two threads, ready for the steps after link_retimes: 2,000,000 made-up
    sightings, of 500 flights on each of 4,000 boards. The flights are 250 pairs that share a movement, and nothing
    about them changes. As in the build, the sightings are read from a file, so they take none of DuckDB's memory."""
    folder = tmp_path_factory.mktemp("long-history")
    con = build.connect(folder / "duckdb-tmp")
    con.execute(f"""
        COPY (SELECT strftime(t, '%Y-%m-%d/%H%M%SZ-') || md5(t::VARCHAR)[:12] AS snapshot_id, t AS fetched_at, 0 AS page, f AS row_id,
                     CASE WHEN f % 2 = 0 THEN 'EY' ELSE 'LY' END AS airline, f::VARCHAR AS flight_no, 'AN AIRLINE' AS airline_name,
                     TIMESTAMP '2026-10-28 10:00' + to_minutes(f // 2) AS sched_local, sched_local AS est_local,
                     'D' AS direction, 'JFK' AS airport, 'NEW YORK-JFK' AS airport_name,
                     'ניו יורק' AS city_he, 'NEW YORK' AS city_en, 'ארהב' AS country_he, 'USA' AS country_en,
                     3 AS terminal, '1-5' AS counters, 'A' AS zone, 'ON TIME' AS status, 'בזמן' AS status_he,
                     md5(f::VARCHAR) AS key_id, sched_local AS sched_utc, false AS sched_ambiguous, false AS sched_nonexistent,
                     est_local AS est_utc, false AS est_ambiguous, false AS est_nonexistent
              FROM (SELECT TIMESTAMP '2026-10-01' + to_minutes(b * 5) AS t, f FROM range(4000) boards(b), range(500) flights(f)))
        TO '{folder / "rows.parquet"}' (FORMAT PARQUET)""")
    con.execute(f"CREATE VIEW staged_rows AS SELECT * FROM '{folder / 'rows.parquet'}'")
    con.execute("""CREATE TABLE staged_counts AS
                   SELECT snapshot_id, fetched_at, false AS incomplete, 1 AS pages, count(*) AS rows_raw, 0 AS duplicate_rows, 0 AS key_conflicts
                   FROM staged_rows GROUP BY ALL""")
    rules.load_receipts(con, None)
    rules.convert_times_and_dedupe(con)
    rules.link_retimes(con)
    con.execute("SET max_temp_directory_size = '0B'")
    yield con
    con.close()


def test_the_observations_step_holds_no_copy_of_the_whole_history(long_history):
    # Measured 2026-12-28 on this history: the step passes from 140 MB up, and the tagged one fails up to 1,066 MB.
    long_history.execute("SET memory_limit = '400MB'")
    rules.build_observations(long_history)
    assert one(long_history, "SELECT count(*) AS n FROM observations")["n"] == 500
    with pytest.raises(duckdb.OutOfMemoryException):
        check_script().tagged_rules().build_observations(long_history)


def test_build_flights_holds_no_copy_of_the_whole_history(long_history):
    long_history.execute("SET memory_limit = '400MB'")
    rules.build_observations(long_history)  # which build_flights reads
    # Measured 2026-12-28 on this history: build_flights passes from 71 MB up. With every sighting held beside its group
    # key, or the boards of every flight counted at once, it fails up to 356 MB. The tagged one stops in its codeshares,
    # which also list every group's members, and still fails at 2,500 MB. What this limit cannot see is a narrower copy
    # of the whole history, each sighting's group key alone: that fits from 121 MB up.
    long_history.execute("SET memory_limit = '150MB'")
    rules.build_flights(long_history)
    assert one(long_history, """SELECT count(*) AS n, min(codeshare_size) AS lo, max(codeshare_size) AS hi,
                                       min(snapshots_seen) AS fewest, max(snapshots_seen) AS most FROM flights""") == {
        "n": 500, "lo": 2, "hi": 2, "fewest": 4000, "most": 4000}
    with pytest.raises(duckdb.OutOfMemoryException):
        check_script().tagged_rules().build_flights(long_history)


# R7 outcomes ----------------------------------------------------------------

def test_outcomes(raw):
    past, future = "2026-10-27T07:00:00", "2026-10-28T10:00:00"   # 05:00Z and 08:00Z
    write_snapshot(raw, at(6), [
        row(flight_no="1", status="DEPARTED"),
        row(flight_no="2", direction="A", status="LANDED", counters=""),
        row(flight_no="3", status="CANCELED"),
        row(flight_no="4", status="ON TIME"),
        row(flight_no="5", status="ON TIME", sched_local=future),
        row(flight_no="6", direction="A", status="NOT FINAL", sched_local=past, counters=""),
    ])
    write_snapshot(raw, at(6, 15), [row(flight_no="4", status="ON TIME")])
    got = {r["flight_no"]: r["outcome"] for r in q(run(raw), "SELECT * FROM flights")}
    assert got == {"1": "departed", "2": "landed", "3": "canceled", "4": "open", "5": "vanished", "6": "dropped"}


def test_vanish_horizon_is_one_hour_past_the_last_appearance(raw):
    # last seen 06:00Z; 08:30 Israel = 06:30Z (dropped), 09:30 Israel = 07:30Z (vanished)
    write_snapshot(raw, at(6), [row(flight_no="1", sched_local="2026-10-27T08:30:00"),
                                row(flight_no="2", sched_local="2026-10-27T09:30:00")])
    write_snapshot(raw, at(6, 15), [row(flight_no="3")])
    got = {r["flight_no"]: r["outcome"] for r in q(run(raw), "SELECT * FROM flights")}
    assert got == {"1": "dropped", "2": "vanished", "3": "open"}


def test_gap_is_measured_from_the_last_appearance(raw):
    for t in (at(6), at(6, 30), at(7)):
        write_snapshot(raw, t, [row()])
    write_snapshot(raw, at(7, 30), [row(flight_no="other")])
    assert one(run(raw), "SELECT outcome FROM flights WHERE flight_no = '001'")["outcome"] == "vanished"


def test_gap_outcome_only_when_the_next_snapshot_is_late(raw):
    write_snapshot(raw, at(6), [row(flight_no="1"), row(flight_no="2", status="DEPARTED")])
    write_snapshot(raw, at(8), [row(flight_no="3")])
    got = {r["flight_no"]: r["outcome"] for r in q(run(raw), "SELECT * FROM flights")}
    assert got == {"1": "gap", "2": "departed", "3": "open"}


# R8 cancellations -----------------------------------------------------------

def test_cancellation_lead_time_is_bracketed(raw):
    write_snapshot(raw, at(6), [row()])
    write_snapshot(raw, at(6, 30), [row()])
    write_snapshot(raw, at(7), [row(status="CANCELED", status_he="בוטלה")])
    f = one(run(raw), "SELECT * FROM flights")
    assert f["canceled_first_seen_at"] == at(7) and f["cancel_announced_after"] == at(6, 30)
    assert f["cancel_lead_min"] == 25 * 60 and f["cancel_lead_max_min"] == 25 * 60 + 30
    assert (f["canceled_at_first_sight"], f["uncanceled"], f["outcome"], f["final_status"]) == (False, False, "canceled", "CANCELED")


def test_canceled_at_first_sight_is_censored(raw):
    write_snapshot(raw, at(6), [row(status="CANCELED")])
    f = one(run(raw), "SELECT * FROM flights")
    assert f["canceled_at_first_sight"] and f["cancel_announced_after"] is None and f["cancel_lead_max_min"] is None
    assert f["cancel_lead_min"] == 26 * 60


def test_cancellation_across_a_collection_hole_is_censored(raw):
    write_snapshot(raw, at(6), [row(flight_no="1"), row(flight_no="2")])
    write_snapshot(raw, at(6, 30), [row(flight_no="1"), row(flight_no="2", status="CANCELED")])
    write_snapshot(raw, at(14), [row(flight_no="1", status="CANCELED"), row(flight_no="2", status="CANCELED")])
    got = {f["flight_no"]: f for f in q(run(raw), "SELECT * FROM flights")}
    assert got["1"]["cancel_lead_censored"] and got["1"]["cancel_bracket_min"] == 450
    assert not got["2"]["cancel_lead_censored"] and got["2"]["cancel_bracket_min"] == 30
    assert not got["2"]["canceled_at_first_sight"]


def test_never_cancelled_flight_has_null_cancel_columns(raw):
    write_snapshot(raw, at(6), [row()])
    f = one(run(raw), "SELECT * FROM flights")
    assert f["cancel_lead_censored"] is None and f["cancel_lead_min"] is None and f["cancel_bracket_min"] is None


def test_uncanceled_flight_keeps_its_cancellation_record(raw):
    write_snapshot(raw, at(6), [row(status="CANCELED")])
    write_snapshot(raw, at(6, 15), [row(status="ON TIME")])
    f = one(run(raw), "SELECT * FROM flights")
    assert f["uncanceled"] and f["canceled_first_seen_at"] == at(6)
    assert (f["final_status"], f["outcome"]) == ("ON TIME", "open")


# Whole pipeline -------------------------------------------------------------

def test_real_fixture_rows_build(raw):
    records = json.loads((FIXTURES / "records.json").read_text(encoding="utf-8"))
    write_snapshot(raw, at(9, 9), records)
    con = run(raw)
    keys = {(r["CHOPER"], r["CHFLTN"], r["CHAORD"], r["CHLOC1"], r["CHSTOL"]) for r in records}
    assert one(con, "SELECT count(*) n FROM flights")["n"] == len(keys)
    assert one(con, "SELECT rows FROM snapshots")["rows"] == len(records)
    ey = one(con, "SELECT * FROM flights WHERE airline = 'EY' AND flight_no = '607'")
    ly = one(con, "SELECT * FROM flights WHERE airline = 'LY' AND flight_no = '9614'")
    assert ey["codeshare_group_id"] == ly["codeshare_group_id"] and ly["operating_flight_no"] == "607"
    assert str(ey["sched_utc_final"]) == "2026-10-26 08:35:00" and ey["outcome"] == "landed"
    assert all(o["change_kind"] == "first" for o in q(con, "SELECT * FROM observations"))


def test_null_estimate_in_the_last_observation_is_kept(raw):
    write_snapshot(raw, at(6), [row(est_local="2026-10-28T10:30:00")])
    write_snapshot(raw, at(6, 15), [row(est_local="")])
    f = one(run(raw), "SELECT * FROM flights")
    assert f["est_local_final"] is None and f["est_utc_final"] is None and f["est_minus_sched_min"] is None


def test_two_page_snapshot_counts_as_one(raw):
    write_snapshot(raw, at(6), [row(flight_no=str(n)) for n in range(5)], pages=2)
    con = run(raw)
    snap = one(con, "SELECT * FROM snapshots")
    assert (snap["pages"], snap["rows"]) == (2, 5)
    assert one(con, "SELECT count(*) n FROM flights")["n"] == 5


def test_flight_with_a_hole_in_its_appearances(raw):
    write_snapshot(raw, at(6), [row()])
    write_snapshot(raw, at(6, 15), [row(flight_no="other")])
    write_snapshot(raw, at(6, 30), [row(status="DELAYED")])
    con = run(raw)
    f = one(con, "SELECT * FROM flights WHERE flight_no = '001'")
    assert (f["snapshots_seen"], f["observations"], f["outcome"]) == (2, 2, "open")
    obs = q(con, "SELECT * FROM observations WHERE flight_no = '001' ORDER BY snap_rn")
    assert obs[1]["prev_observed_at"] == at(6) and obs[1]["changed_fields"] == ["status"]


def test_snapshot_gap_is_recorded(raw):
    write_snapshot(raw, at(6), [row()])
    write_snapshot(raw, at(6, 15), [row()])
    gaps = [s["gap_before_s"] for s in q(run(raw), "SELECT * FROM snapshots ORDER BY snap_rn")]
    assert gaps == [None, 900]


def test_unexpected_file_layout_raises(raw):
    write_snapshot(raw, at(6), [row()])
    stray = raw / "stray.json.gz"
    stray.write_bytes(next(raw.rglob("page-000.json.gz")).read_bytes())
    with pytest.raises(ValueError, match="path"):
        run(raw)


def test_cli_writes_parquet(raw, tmp_path, capsys):
    write_snapshot(raw, at(6), [row(), row(flight_no="2")])
    out = tmp_path / "model"
    assert build.main(["--raw", str(raw), "--out", str(out)]) == 0
    assert "flights: 2 rows" in capsys.readouterr().out
    n = duckdb.sql(f"SELECT count(*) FROM '{out / 'flights.parquet'}'").fetchone()[0]
    assert n == 2 and (out / "observations.parquet").exists() and (out / "snapshots.parquet").exists()


def test_cli_without_snapshots_fails(tmp_path):
    assert build.main(["--raw", str(tmp_path), "--out", str(tmp_path / "m")]) == 2


def test_report_summarises_the_model(raw, tmp_path, capsys):
    write_snapshot(raw, at(6), [row(), row(flight_no="2", status="CANCELED"), row(flight_no="3", airline="EY", counters="12-21")])
    write_snapshot(raw, at(6, 15), [row(sched_local="2026-10-28T13:00:00"), row(flight_no="2", status="CANCELED"),
                                    row(flight_no="3", airline="EY", counters="12-21"), row(flight_no="9614", counters="12-21")])
    out = tmp_path / "model"
    assert build.main(["--raw", str(raw), "--out", str(out)]) == 0
    assert report.main(["--model", str(out)]) == 0
    text = capsys.readouterr().out
    assert "## Coverage" in text and "| 2 |" in text and "Snapshots dropped: 0 incomplete" in text
    assert "Flights with a retime link: 1" in text
    assert "Flights seen CANCELED: 1. Already cancelled when first seen: 1." in text
    assert "Source: Israel Airports Authority" in text
    assert "| counters | 2 | 2 |" in text
    assert report.main(["--model", str(tmp_path / "nope")]) == 2


def test_many_snapshot_files_build_within_a_small_memory_limit(raw):
    """DuckDB reserves a read buffer per gzipped file sized from maximum_object_size. At 256 MB the 17 real
    snapshots of 2026-10-29 exhausted the default limit on an 8 GB Mac; the cap now matches the collector's."""
    for i in range(20):
        write_snapshot(raw, at(6 + i // 4, (i % 4) * 15), [row(status=f"S{i}")])
    con = build.connect(raw.parent / "duckdb-tmp", memory_limit="1GB", threads=2)
    assert build.run(con, raw, None, raw.parent / "stage")["snapshots"] == 20


def test_every_reply_the_collector_archives_fits_the_model_reader():
    from collector import core
    assert rules.MAX_REPLY_BYTES >= core.MAX_BODY_BYTES
