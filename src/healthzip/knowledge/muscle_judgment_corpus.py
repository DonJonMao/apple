"""Explicit registration of exact, reviewed open-access method passages."""

from lxml import etree, html

from .store import digest, now

LICENSE = "https://creativecommons.org/licenses/by/4.0/"
PARSER = "muscle-judgment-publisher-passages-1"
_PASSAGE_DIGESTS = {
    "MJ-CORATELLA-2022": ("a84cd8aa4208649637b4bd7fc95aa6fb2f24c3fa52cfe58827753ae9e30a7ae6",
                            "684f4e5f179ec6b903d41caa99096a63c870fb58b63503991c81fb167b41546a"),
    "MJ-RIBEIRO-2013": ("5256b1b33cc76111cca84d64850b6734b2b7ac83368ee3c6200c41bacf4b8085",
                          "58630b558d4ff1a899064439f0d518dd89123715a9c113e4a11f71b295316343"),
    "MJ-MITTER-2022": ("3de90f17cc3928668371a0913a92acbc4c8043daa9c337c0d0639cd6b6bfd3ff",),
    "MJ-STEELE-2017": ("b6acfa929c2ce7121d66240614447a77cbf13c0d59545f0b913d5bc7a1fa230e",),
}

# Prefixes identify paragraphs within versioned publisher sections. The actual
# text and its digest come from the supplied snapshots, never from summaries.
PUBLIC_MUSCLE_METHODS = (
    {
        "id": "MJ-CORATELLA-2022", "filename": "coratella.html", "doi": "10.1186/s40798-022-00492-1",
        "title": "Appropriate Reporting of Exercise Variables in Resistance Training Protocols: Much more than Load and Number of Repetitions",
        "authors": "Giuseppe Coratella", "publisher_download": "https://link.springer.com/article/10.1186/s40798-022-00492-1", "topic": "specificity", "role": "support", "section": "Conclusion",
        "records": ("Appropriate reporting of the exercise variables in resistance training protocol includes",
                    "Moreover, quantifying the volume of each resistance exercise requires"),
        "statement": "Load and repetitions alone omit technique and other reproducible within-exercise conditions needed for comparisons.",
        "population": "resistance-exercise methods review", "task": "reporting within-exercise variables",
        "limits": "This is a reporting framework, not an individual response estimate or a muscle mapping.",
    },
    {
        "id": "MJ-RIBEIRO-2013", "filename": "scielo.html", "doi": "10.5007/1980-0037.2013v15n5p527",
        "title": "Effect of the manipulation of exercise order in the tri-set training system",
        "authors": "Alex Silva Ribeiro et al.", "publisher_download": "https://www.scielo.br/j/rbcdh/a/WzQpFFdc4Mzfxn8dxDTqMtw/?lang=en", "topic": "order", "role": "limit", "section": "Discussion",
        "records": ("Previous studies that investigated the influence of exercise order on a training program",
                    "Although adopting an important methodological control, the present study has some limitations."),
        "statement": "The interpretation of exercise order depends on the rest and exercise protocol; one chest tri-set cannot explain an individual's change.",
        "population": "resistance-trained men", "task": "one chest tri-set with short transitions",
        "limits": "Applicable as a limit to interpretation, without an effect size or a causal claim for ordinary sets.",
    },
    {
        "id": "MJ-MITTER-2022", "filename": "plos.xml", "doi": "10.1371/journal.pone.0268074",
        "title": "Reproducibility of strength performance and strength-endurance profiles: A test-retest study",
        "authors": "Bernhard Mitter et al.", "publisher_download": "https://journals.plos.org/plosone/article/file?id=10.1371%2Fjournal.pone.0268074&type=manuscript", "topic": "reliability", "role": "limit", "section": "Experimental approach",
        "records": ("A test-retest design was used to determine the participants’ maximum strength and strength-endurance",),
        "statement": "The retest recalculated relative-load bench tests from each visit's maximum, so its protocol does not quantify error in ordinary fixed-load submaximal work.",
        "population": "resistance-trained adults", "task": "free-weight bench repetition maxima with visit-specific relative load",
        "limits": "Use the protocol contrast to bound scope, not to assign this person's repeatability error.",
    },
    {
        "id": "MJ-STEELE-2017", "filename": "steele.xml", "doi": "10.7717/peerj.4105",
        "title": "Ability to predict repetitions to momentary failure is not perfectly accurate, though improves with resistance training experience",
        "authors": "James Steele et al.", "publisher_download": "https://www.ebi.ac.uk/europepmc/webservices/rest/PMC5712461/fullTextXML", "topic": "effort", "role": "limit", "section": "Discussion",
        "records": ("The current study examined the ability of participants to predict the number of repetitions",),
        "statement": "Perceived remaining repetitions were imperfect predictions with the studied exercise, load and familiarity conditions.",
        "population": "participants with different levels of resistance training experience",
        "task": "predicting remaining repetitions to momentary failure before the exercise",
        "limits": "This is uncertainty context for stated effort, not a conversion from RIR to unrecorded repetitions or a fixed error estimate.",
        "requirements": ["direct_rir"],
    },
)


def _section(node, filename):
    if filename.endswith(".xml"):
        return node.getparent().findtext("title")
    parent = node.getparent()
    if parent.get("class") == "articleSection":
        return next((x.text_content().strip() for x in node.itersiblings(preceding=True)
                     if x.xpath('./strong|./b') and x.text_content().strip().isupper()), None)
    return parent.getparent().findtext("h2")


def _passages(pub, raw):
    if (not raw or len(raw) > 4_000_000 or pub["doi"].lower().encode() not in raw.lower()
            or b"creativecommons.org/licenses/by/4.0/" not in raw):
        raise ValueError("Publisher identity or open-access terms do not match the reviewed document")
    doc = (etree.fromstring(raw, etree.XMLParser(resolve_entities=False, no_network=True))
           if pub["filename"].endswith(".xml") else html.fromstring(raw))
    records = []
    for prefix in pub["records"]:
        passage = []
        for node in doc.xpath("//body//p"):
            value = " ".join(" ".join(node.itertext()).split())
            if value.startswith(prefix) and (_section(node, pub["filename"]) or "").strip().casefold() == pub["section"].casefold():
                passage.append(value)
        if len(passage) != 1:
            raise ValueError(f"Unexpected publisher content for {pub['id']} / {pub['section']}")
        records.append({"text": passage[0], "section_path": pub["section"],
                        "locator": {"section": pub["section"], "paragraph_start": prefix, "doi": pub["doi"]}})
    if tuple(digest(row["text"].encode()) for row in records) != _PASSAGE_DIGESTS[pub["id"]]:
        raise ValueError("The exact reviewed paragraphs differ from this publisher snapshot")
    return records


def register_public_muscle_method(workbench, source_id, raw, *, operator):
    """Register reviewed passages only. Model, display and export grants stay empty."""
    pub = next((row for row in PUBLIC_MUSCLE_METHODS if row["id"] == source_id), None)
    if pub is None or not isinstance(operator, str) or not operator.strip():
        raise ValueError("Select a reviewed publisher document and identify the registering operator")
    records = _passages(pub, raw)
    source = {"source_id": pub["id"], "title": pub["title"], "authors": pub["authors"], "doi": pub["doi"],
              "canonical_url": "https://doi.org/" + pub["doi"], "corpus_roles": ["research"]}
    rights = {"license_id": "CC-BY-4.0", "license_url": LICENSE, "index_allowed": True,
              "redistribution_allowed": True, "derivative_redistribution_allowed": True,
              "scope_policy_version": "publisher-article-text-only-1"}
    sha256 = digest(raw)
    library = workbench.lib
    library.seed({"sources": [source]}, {"cards": []})
    canonical, = library.resolve(source["source_id"])
    version = f"{canonical}:fulltext:{sha256[:20]}:{PARSER}"
    if library.sources.execute("SELECT 1 FROM version WHERE version_id=?", (version,)).fetchone() is None:
        library.record_version(canonical, raw, "fulltext", {"registered_by": operator.strip(), "acquisition": "operator_supplied_publisher_snapshot"},
                               source, rights, "matched", records, PARSER)
    ids = [f"{version}:s{n:05d}" for n, _ in enumerate(records)]
    claim_version = "1-" + sha256[:20]
    claim = {"claim_id": pub["id"], "version": claim_version, "statement": pub["statement"],
             "scope": {"population": pub["population"], "task": pub["task"],
                       "muscle_judgment": [{"topic": pub["topic"], "role": pub["role"],
                                            "outcomes": ["fixed_load_repetitions"], "span_ids": ids,
                                            "requirements": pub.get("requirements", [])}]},
             "limitations": [pub["limits"]],
             "evidence_links": [{"source_id": canonical, "source_version_id": version, "span_ids": ids}]}
    if library.theories.execute("SELECT 1 FROM source_claim WHERE claim_id=? AND version=?",
                                (claim["claim_id"], claim_version)).fetchone() is None:
        workbench.review_claim(claim, {"reviewer_kind": "ai_assisted", "reviewer": "Codex passage and applicability review",
            "reviewed_at": now(), "rationale": "Exact body paragraphs and protocol limitations matched the supplied publisher version.",
            "content_checked": True, "independent_expert_validation": False})
    return {**source, "source_id": canonical, "license_url": LICENSE, "snapshot_sha256": sha256,
            "source_version_id": version, "topic": pub["topic"], "claim_id": pub["id"], "claim_version": claim_version,
            "section": pub["section"], "span_sha256": {sid: digest(row["text"].encode()) for sid, row in zip(ids, records, strict=True)}}
