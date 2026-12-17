"""Conservative checks for explicit employment transitions in the evidence."""
import re

from casp_mem.errors import GuardViolation


def check_obsolete_employment(old, candidate, evidence):
    promotion = re.search(r'\bpromoted to\s+(?:an?\s+)?([\w-]+(?:\s+[\w-]+){0,3}?)\s+at\b', evidence, re.I)
    if promotion:
        title = promotion.group(1)
        # The old modifier must not be silently attached to the new title.
        old_title = re.search(r'\bas\s+(?:an?\s+)?(senior)\s+director\b', old, re.I)
        if old_title and re.search(r'\b' + re.escape(old_title.group(1)) + r'\s+' + re.escape(title) + r'\b', candidate, re.I):
            raise GuardViolation('obsolete job title qualifier retained in promoted title')
    transition = re.search(r'\bfrom\s+being\s+employed\s+to\s+self.employed\b', evidence, re.I)
    old_job = re.search(r'\bworks?\s+at\s+[^.!?;]+?\s+as\s+(?:an?\s+)?[\w -]+', old, re.I)
    if transition and old_job:
        for occurrence in re.finditer(re.escape(old_job.group().strip()), candidate, re.I):
            prefix = candidate[max(0, occurrence.start() - 20):occurrence.start()]
            if not re.search(r'\b(?:previously|formerly|formerly had)\s*$', prefix, re.I):
                raise GuardViolation('obsolete employment retained as current after transition')
