/**
 * Short names for the API schemas the web app uses. Every type here is an alias
 * of @coverage/api-types, which is generated from apps/api/openapi.json; never
 * describe an API shape by hand.
 */
import type { components } from "@coverage/api-types";

type Schemas = components["schemas"];

export type MutationId = Schemas["MutationId"];
export type Result = Schemas["Result"];
export type Verdict = Schemas["Verdict"];
export type RunStatus = Schemas["RunStatus"];
export type HashAlgorithmValue = Schemas["HashAlgorithm"];
export type SignatureForm = Schemas["SignatureForm"];
export type SignatureChoice = Schemas["SignatureChoice"];
export type KeyType = Schemas["KeyType"];
export type ErrorDetail = Schemas["ErrorDetail"];

// Containers, builder, uploads and downloads (PRD F2, F3, F10)
export type ContainerOrigin = Schemas["ContainerOrigin"];
export type ContainerOut = Schemas["ContainerOut"];
export type ContainerPage = Schemas["ContainerPage"];
export type BuildContainerForm = Schemas["Body_buildContainer"];
export type SampleFileOut = Schemas["SampleFileOut"];
export type SamplesOut = Schemas["SamplesOut"];
export type UploadStart = Schemas["UploadStart"];
export type EvidenceUploadStart = Schemas["EvidenceUploadStart"];
export type UploadTicketOut = Schemas["UploadTicketOut"];
export type DownloadOut = Schemas["DownloadOut"];

// Inspector (PRD F3, F4)
export type InspectorOut = Schemas["InspectorOut"];
export type InspectionOut = Schemas["InspectionOut"];
export type MemberOut = Schemas["MemberOut"];
export type MemberRole = Schemas["MemberRole"];
export type VerificationOut = Schemas["VerificationOut"];
export type CheckOut = Schemas["CheckOut"];
export type CheckKind = Schemas["CheckKind"];
export type Outcome = Schemas["Outcome"];
export type TurtleSourceOut = Schemas["TurtleSourceOut"];

// Mutations as the diff page reads them (PRD F9)
export type MutationOut = Schemas["MutationOut"];
export type MutationPage = Schemas["MutationPage"];
export type MemberComparisonOut = Schemas["MemberComparisonOut"];
export type MemberChangeOut = Schemas["MemberChangeOut"];
export type DiffOut = Schemas["DiffOut"];
export type DiffLineOut = Schemas["DiffLineOut"];
export type HashImpactOut = Schemas["HashImpactOut"];
export type HashImpactsOut = Schemas["HashImpactsOut"];

// Coverage matrix (PRD F8)
export type MatrixColumnOut = Schemas["MatrixColumnOut"];
export type MatrixCellOut = Schemas["MatrixCellOut"];
export type ColumnSummaryOut = Schemas["ColumnSummaryOut"];
export type RowSummaryOut = Schemas["RowSummaryOut"];
export type MatrixOut = Schemas["MatrixOut"];
export type PlanVerifierOut = Schemas["PlanVerifierOut"];
