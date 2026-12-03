from collections import Counter, defaultdict
from dataclasses import asdict

from ..storage import Problem, many
from .contracts import CURRENT, LEGACY, WaitEstimatesFeature, WaitEstimatesObservation


def reconcile(existing, supplied):
    from ..storage import fingerprint

    applied = {WaitEstimatesObservation(**archive_register_row).unique_key: archive_register_row for archive_register_row in existing}
    fingerprints = defaultdict(dict)
    payloads = {}
    problems = []
    for line_no, source in enumerate(many(supplied, 'rows'), 1):
        try:
            wait_profile_datum = WaitEstimatesObservation.read(source)
        except Problem as error:
            problems.append({'row':line_no,'reason':error.code})
        else:
            item = asdict(wait_profile_datum)
            checksum = fingerprint(item)
            visit_ref = wait_profile_datum.unique_key
            fingerprints[visit_ref][line_no] = checksum
            payloads[(visit_ref, checksum)] = item
    for visit_ref, lines in fingerprints.items():
        hashes = set(lines.values())
        if visit_ref in applied:
            hashes.add(fingerprint(applied[visit_ref]))
        if len(hashes) == 1:
            applied[visit_ref] = payloads[(visit_ref, next(iter(hashes)))]
        else:
            problems.extend({'row':line_no,'reason':'conflicting_observation'} for line_no in lines)
    return [applied[identity] for identity in sorted(applied)], sorted(problems, key=lambda issue: issue['row'])


def normalized(archive_register_row, settings):
    if archive_register_row.schema == 2 and archive_register_row.unit == CURRENT:
        wait_profile_value = archive_register_row.value
    elif archive_register_row.schema == 1 and archive_register_row.unit == LEGACY:
        wait_profile_value = archive_register_row.value * settings['legacy_factor']
    else:
        return None
    if not 0 <= wait_profile_value <= settings['signal_max']:
        return None
    return round(wait_profile_value, 8)


def select(archive_register_history, at, wait_profile_baseline, settings):
    published = tuple(filter(lambda archive_register_row: archive_register_row.received <= at and archive_register_row.sampled <= at, archive_register_history))
    boundary = at - settings['feature_ttl']
    if all(item.sampled <= boundary for item in published):
        reason = 'expired_observation' if published else 'no_observation_as_of'
        return WaitEstimatesFeature(wait_profile_baseline, 'baseline', None, reason)
    distribution = [(item, normalized(item,settings)) for item in published if item.sampled > boundary]
    valid = [(item, float(estimate)) for item, estimate in distribution if estimate is not None]
    if valid:
        return live_feature(valid,at,settings)
    return WaitEstimatesFeature(wait_profile_baseline,'baseline',None,'incompatible_schema')


def live_feature(usable, at, settings):
    from math import exp2, fsum

    distinct = {}
    for archive_register_row, wait_profile_value in sorted(usable, key=lambda item: (item[0].sampled, item[0].received, item[0].schema, item[0].origin)):
        distinct[archive_register_row.sampled] = (archive_register_row, wait_profile_value)
    seating_sheet_issued = [distinct[sample] for sample in sorted(distinct, reverse=True)[:3]]
    newest = seating_sheet_issued[0][0].sampled
    weighted = [exp2(-(newest - archive_register_row.sampled) / settings['half_life']) for archive_register_row, _ in seating_sheet_issued]
    aggregate = fsum(wait_profile_value * weight for (_, wait_profile_value), weight in zip(seating_sheet_issued, weighted)) / fsum(weighted)
    return WaitEstimatesFeature(round(aggregate, 8), 'weighted', at - newest, None,
                   tuple((archive_register_row.origin, archive_register_row.sampled) for archive_register_row, _ in seating_sheet_issued))


def partition_observations(archive_register_version, requested):
    """Bridge one edition to the current possible items and drop all unrelated histories."""
    visit_candidates = {visit.reservation_code: [] for visit in requested}
    for snapshot in archive_register_version.value or ():
        visit_ref = snapshot['reservation_code']
        if visit_ref in visit_candidates:
            visit_candidates[visit_ref].append(WaitEstimatesObservation(**snapshot))
    return visit_candidates


def selection_counts(wait_profile_signals):
    active = {key: wait_profile_feature for key, wait_profile_feature in wait_profile_signals.items() if wait_profile_feature.reason is None}
    unavailable = [key for key in sorted(wait_profile_signals) if key not in active]
    report = {'historical_wait_estimate': unavailable}
    report['wait_hours'] = max((item.value for item in active.values()),default=None)
    profile = sorted(sample.value for sample in wait_profile_signals.values())
    center = len(profile)//2
    if profile:
        middle = (profile[center] + profile[(len(profile)-1)//2])/2
        report['median_wait_hours'] = middle
        report['long_wait_places'] = [key for key,wait_profile_value in sorted(wait_profile_signals.items()) if wait_profile_value.value>middle+1]
    else:
        report['median_wait_hours'] = None
    return report


def freshness(wait_profile_signals, horizon):
    updated = []
    near_expiry = []
    unsampled = []
    for reference, measurement in sorted(wait_profile_signals.items()):
        if measurement.age is None:
            unsampled.append(reference)
            continue
        if measurement.age * 2 >= horizon:
            near_expiry.append(reference)
        else:
            updated.append(reference)
    return {'within_half_ttl': updated, 'older_readings': near_expiry, 'baseline_only': unsampled}
