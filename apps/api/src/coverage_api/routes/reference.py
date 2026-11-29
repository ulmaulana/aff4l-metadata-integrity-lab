"""Public reference data: the mutation catalog, the verifiers and the bundled samples.

These hold no user data and are readable without signing in, so the method and
the demonstration pages work for visitors.
"""

import hashlib

from fastapi import APIRouter

from coverage_api import schemas
from coverage_api.errors import COMMON_RESPONSES
from coverage_api.security import Context
from coverage_core.builder import sample_files
from coverage_core.mutations import CATALOG
from coverage_core.profile import Profile
from coverage_core.spec import HashAlgorithm, SignatureForm
from coverage_db.runs import runs_in_service

router = APIRouter(prefix="/api", tags=["reference"], responses=COMMON_RESPONSES)


@router.get("/catalog", operation_id="listMutationCatalog", response_model=schemas.CatalogOut)
def list_mutation_catalog(
    hash_algorithm: HashAlgorithm = HashAlgorithm.SHA256,
    signature_form: SignatureForm = SignatureForm.CMS,
) -> schemas.CatalogOut:
    """M1 to M12 with the protections that cover each element under the profile."""
    profile = Profile(hash_algorithm, signature_form)
    return schemas.CatalogOut(
        profile=schemas.ProfileOut(hash_algorithm=hash_algorithm, signature_form=signature_form),
        entries=[
            schemas.CatalogEntryOut.model_validate(spec.to_dict(profile))
            for spec in CATALOG.values()
        ],
    )


@router.get("/verifiers", operation_id="listVerifiers", response_model=schemas.VerifiersOut)
def list_verifiers(context: Context) -> schemas.VerifiersOut:
    """Every verifier adapter with its declared capability table."""
    verifiers = []
    for adapter in context.adapters().values():
        table = adapter.capabilities
        verifiers.append(
            schemas.VerifierOut(
                key=adapter.key,
                display_name=adapter.display_name,
                version=adapter.version,
                mode=adapter.mode,
                runs_in_service=runs_in_service(adapter.key, adapter.mode),
                capability_confirmed=table.confirmed,
                capability_source=table.source,
                protections={p.value: s for p, s in table.protections.items()},
            )
        )
    return schemas.VerifiersOut(verifiers=verifiers)


@router.get("/samples", operation_id="listSampleFiles", response_model=schemas.SamplesOut)
def list_sample_files() -> schemas.SamplesOut:
    """The bundled demonstration files the builder uses by default."""
    return schemas.SamplesOut(
        files=[
            schemas.SampleFileOut(
                name=item.name, size=len(item.data), sha256=hashlib.sha256(item.data).hexdigest()
            )
            for item in sample_files()
        ]
    )
