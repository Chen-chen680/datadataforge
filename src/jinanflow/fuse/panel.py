"""Complete cell x hour panel (T13).

pickups = event counts; source-missing hours are NaN, never 0 (rule 一.6);
AQ and wobs by IDW to the cell centroid with an imputed flag; wfc/oracle weather from the
nearest point; facility counts by class; holiday flags by date. Also generates the alignment
matrix for the data description.
"""
