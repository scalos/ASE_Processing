"""Lobe grouping of the 68 Desikan (aparc) cortical regions and its colors, shared by the CBF figures."""

LOBES = {"frontal": "superiorfrontal rostralmiddlefrontal caudalmiddlefrontal parsopercularis parstriangularis parsorbitalis "
                    "lateralorbitofrontal medialorbitofrontal precentral paracentral frontalpole",
         "parietal": "superiorparietal inferiorparietal supramarginal postcentral precuneus",
         "lateral temporal": "superiortemporal middletemporal inferiortemporal bankssts fusiform transversetemporal",
         "medial temporal and pole": "entorhinal parahippocampal temporalpole",
         "occipital": "lateraloccipital lingual cuneus pericalcarine",
         "cingulate and insula": "rostralanteriorcingulate caudalanteriorcingulate posteriorcingulate isthmuscingulate insula"}
# Dark2 without its orange: blue and orange mean PASL and pCASL in the other figures
LC = dict(zip(LOBES, ["#1b9e77", "#e6ab02", "#7570b3", "#e7298a", "#66a61e", "#a6761d"]))


def lobe_of(region):
    """Lobe of an aparc region name, bare ('entorhinal') or prefixed ('ctx-lh-entorhinal'); None if not cortical."""
    name = region.split("-", 2)[-1]
    return next((k for k, v in LOBES.items() if name in v.split()), None)
