"""Where a collection's data came from.

Its providers, with this instance last as processor and host, the published collections it was
derived from and those derived from it, and the source pages of its data.
"""

from __future__ import annotations

from typing import Any

from open_geo_service.data_registry.services import datasets as registry_datasets
from open_geo_service.features import templates as feature_templates
from open_geo_service.ingestions import services as ingestion_services
from open_geo_service.ingestions.schemas import ArtifactRecord
from open_geo_service.shared.licences import declared_providers, source_name
from open_geo_service.stac import document_parts
from open_geo_service.stac import links as stac_links
from open_geo_service.stac.processing import processing_fields
from open_geo_service.storage import layout


def _derived_from(artifact: ArtifactRecord, where: stac_links.Links) -> list[dict[str, str]]:
    """A `derived_from` link to each published collection *artifact* was computed from.

    An input that is not published has no collection to link to, so it is left out.
    """
    links: list[dict[str, str]] = []
    for recorded in ingestion_services.recorded_inputs(artifact):
        input_id = str(recorded["collection_id"])
        source = ingestion_services.stac_eligible_artifact(input_id)
        if source is not None:
            href = where.document(stac_links.collection(layout.kind_of(source.format), input_id))
            links.append({"rel": "derived_from", "href": href, "type": "application/json", "title": input_id})
    return links


def _source_for(dataset_id: str, where: stac_links.Links) -> list[dict[str, str]]:
    """A `source_for` link to each published collection computed from *dataset_id*, the inverse of `_derived_from`.

    So a client that starts from an input finds what was made from it without reading every
    collection. Read from the same published records as the rest of the document.
    """
    links: list[dict[str, str]] = []
    for output_id, output in sorted(ingestion_services.stac_eligible_artifacts_by_dataset().items()):
        inputs = {str(recorded["collection_id"]) for recorded in ingestion_services.recorded_inputs(output)}
        if output_id != dataset_id and dataset_id in inputs:
            href = where.document(stac_links.collection(layout.kind_of(output.format), output_id))
            links.append({"rel": "source_for", "href": href, "type": "application/json", "title": output_id})
    return links


def _published_providers(
    source_dataset: dict[str, Any], where: stac_links.Links, processor: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """The template's providers, then this instance as the one `host`, last.

    The template names who made the data, so a provider it declares without roles is the
    `producer`. Only this instance hosts the copy being served, so a `host` role declared in a
    template is dropped rather than published as a second host; a provider that was only a host
    (an upstream mirror) stays listed without roles, since it need not have made the data. When
    this instance also processed the data, it is one provider with both roles rather than two
    entries of the same name, and the processor's `processing:*` fields sit on that entry. The
    host's `url` is the instance itself, where its operator is reached. Every collection kind and
    its README share this, so each carries a producer and exactly one host, as STAC checkers expect.
    """
    from open_geo_service import config as api_config

    providers = []
    for provider in declared_providers(source_dataset):
        entry = {key: value for key, value in provider.items() if key != "roles"}
        declared = provider.get("roles") or []
        roles = [role for role in declared if role != "host"] if declared else ["producer"]
        if roles:
            entry["roles"] = roles
        providers.append(entry)

    if processor is not None:
        providers.append({**processor, "roles": [*processor["roles"], "host"]})
    else:
        providers.append({"name": api_config.get_name(), "roles": ["host"], **_instance_url(where)})
    return providers


def _instance_url(where: stac_links.Links) -> dict[str, str]:
    """A provider's `url` naming this instance, where the document can name it."""
    url = where.instance("/")
    return {"url": url} if url is not None else {}


def _processor_provider(artifact: ArtifactRecord, where: stac_links.Links) -> dict[str, Any]:
    """This instance as the `processor` of a collection it ingested or derived.

    An ingest clips and often aggregates its source, and a workflow output is computed from its
    inputs, so the instance processed both; it produced neither. The template's provider stays
    the producer, which makes the collection a Portolan mirror with `via` links to the source.
    The processing extension accepts its fields on a Collection only under a producer or
    processor provider, an asset, or summaries; at the root they do not validate.
    """
    provider: dict[str, Any] = {
        "name": document_parts._get_catalog_title(),
        "roles": ["processor"],
        **_instance_url(where),
        "processing:datetime": document_parts._stac_datetime(artifact.created_at),
    }
    if artifact.provenance is not None and artifact.provenance.ogs_version is not None:
        provider["processing:software"] = {"open-geo-service": artifact.provenance.ogs_version}
    provider.update(processing_fields(artifact))
    return provider


def _source_links(dataset_id: str, template: dict[str, Any]) -> list[dict[str, str]]:
    """A `via` link to each source page a collection's data originated from, titled with the source's name.

    The template's `source_url` when it declares one. A workflow output whose template does not
    (the built-in normals and anomalies) names the sources of the inputs it was made from,
    following an input that is itself derived back to where its data came from.
    """
    titles: dict[str, str] = {}
    seen: set[str] = set()

    def visit(current_id: str, current_template: dict[str, Any]) -> None:
        if current_id in seen:
            return
        seen.add(current_id)
        source_url = current_template.get("source_url")
        if isinstance(source_url, str) and source_url.strip():
            titles.setdefault(source_url.strip(), source_name(current_template) or "Source")
            return
        artifact = ingestion_services.every_published_artifact(current_id)
        for recorded in ingestion_services.recorded_inputs(artifact) if artifact is not None else []:
            input_id = str(recorded["collection_id"])
            input_template = (
                registry_datasets.get_dataset(input_id) or feature_templates.get_feature_template(input_id) or {}
            )
            visit(input_id, input_template)

    visit(dataset_id, template)
    return [{"rel": "via", "href": url, "type": "text/html", "title": title} for url, title in titles.items()]
