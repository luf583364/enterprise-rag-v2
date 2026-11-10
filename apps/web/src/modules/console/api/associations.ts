import type { AssociationCatalog, AssociationDefinition, AssociationDraft, AssociationDocumentPreview, DocumentEntityScope } from "@shared/associations";
import { consoleFetchJson } from "./client";

const root = "/api/admin/entity-registry";
export const getAssociationCatalog = () => consoleFetchJson<AssociationCatalog>(`${root}/association-catalog`);
export const discoverAssociations = () => consoleFetchJson<AssociationDefinition[]>(`${root}/associations/discover`, { method: "POST" });
export const validateAssociation = (definition: AssociationDefinition) =>
  consoleFetchJson<{ valid: boolean; reason_codes: string[] }>(`${root}/associations/validate`, {
    method: "POST", body: JSON.stringify(definition),
  });
export const saveAssociation = (definition: AssociationDefinition, revision: number | null) =>
  consoleFetchJson<AssociationDraft>(`${root}/associations/${encodeURIComponent(definition.association_id)}`, {
    method: "PUT", body: JSON.stringify({ definition, expected_revision: revision }),
  });
export const getAssociationDocuments = (kb: string) => consoleFetchJson<{
  documents: { document_id: string; display_name: string; status: string; enabled: boolean }[];
}>(`/api/admin/knowledge-base-operations/kb/${encodeURIComponent(kb)}/documents`);
export const previewAssociationDocument = (kb: string, document: string) =>
  consoleFetchJson<AssociationDocumentPreview>(`${root}/association-documents/${encodeURIComponent(kb)}/${encodeURIComponent(document)}`);
export const prepareDocumentAssociation = (scope: DocumentEntityScope, basis: string) =>
  consoleFetchJson<AssociationDefinition>(`${root}/association-documents`, { method: "POST", body: JSON.stringify({ scope, basis }) });
