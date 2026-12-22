/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
import { useParams } from "next/navigation";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { Input, InputGroup } from "@makeplane/propel/components/input";
import { Logo } from "@plane/blocks/emoji-icon-picker";
import { Select } from "@plane/blocks/select";
import { setToast } from "@plane/blocks/toast";
import type {
  TIssueCustomProperty,
  TIssueCustomPropertyTableColumn,
  TIssueCustomPropertyType,
  TLogoProps,
} from "@plane/types";
import { isOneOf, ISSUE_CUSTOM_PROPERTY_TYPES, readField } from "@plane/types";
// local imports
import { CustomPropertyIcon } from "@/components/issues/issue-detail/custom-properties/property-icon";
import { useIssueTypes } from "@/hooks/store/use-issue-types";
import { DerivationSettings } from "./derivation-settings";
import { TableColumnsEditor, useTableColumnsDraft } from "./table-columns";
import { useDerivationDraft } from "./use-derivation-draft";
import { getApiErrorBody, getApiErrorMessage } from "@/helpers/error.helper";
import type { TPropertyCreateBody, TPropertyUpdateBody } from "@/services/issue";

export type TCustomPropertyOperationsCallbacks = {
  createProperty: (data: TPropertyCreateBody) => Promise<TIssueCustomProperty>;
  updateProperty: (propertyId: string, data: TPropertyUpdateBody) => Promise<TIssueCustomProperty>;
};

type TIssueTypeOption = { id: string; name: string; logo_props?: TLogoProps };

type TCreateUpdateCustomPropertyFormProps = {
  propertyToUpdate?: TIssueCustomProperty;
  operationsCallbacks: TCustomPropertyOperationsCallbacks;
  onClose: () => void;
};

/** The translation key of a property type label; a work item reference has its own. */
export const getPropertyTypeLabelKey = (propertyType: TIssueCustomPropertyType, relationType?: string | null) =>
  propertyType === "RELATION" && relationType === "ISSUE"
    ? "work_item_custom_properties.types.work_item"
    : `work_item_custom_properties.types.${propertyType.toLowerCase()}`;

/** The API's reason a property could not be saved, e.g. a derivation that would form a cycle. */
const getSaveErrorMessage = (error: unknown): string | undefined => {
  const derivationConfig = readField(getApiErrorBody(error), "derivation_config");
  const derivationError: unknown = Array.isArray(derivationConfig) ? derivationConfig[0] : derivationConfig;
  return (typeof derivationError === "string" ? derivationError : undefined) ?? getApiErrorMessage(error);
};

/** Where the values come from: a table brings its columns, any other type its derivation. */
const getValueSource = (
  isTable: boolean,
  columns: TIssueCustomPropertyTableColumn[] | undefined,
  draft: Pick<ReturnType<typeof useDerivationDraft>, "derivation" | "derivationConfig">
): TPropertyUpdateBody =>
  isTable ? { settings: { columns } } : { derivation: draft.derivation, derivation_config: draft.derivationConfig };

export const CreateUpdateCustomPropertyForm = observer(function CreateUpdateCustomPropertyForm(
  props: TCreateUpdateCustomPropertyFormProps
) {
  const { propertyToUpdate, operationsCallbacks, onClose } = props;
  // router
  const { projectId } = useParams();
  // i18n
  const { t } = useTranslation();
  // store hooks
  const { getActiveProjectIssueTypes, getIssueTypeById } = useIssueTypes();
  // states
  const [displayName, setDisplayName] = useState(propertyToUpdate?.display_name ?? "");
  const [propertyType, setPropertyType] = useState<TIssueCustomPropertyType>(propertyToUpdate?.property_type ?? "TEXT");
  const [issueTypeIds, setIssueTypeIds] = useState<string[]>(propertyToUpdate?.issue_types ?? []);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const table = useTableColumnsDraft(propertyToUpdate);
  // derived values
  const issueTypes = getActiveProjectIssueTypes(projectId?.toString()) ?? [];
  const selectedIssueTypes = issueTypeIds.flatMap((typeId) => getIssueTypeById(typeId) ?? []);
  const [onlyIssueType] = selectedIssueTypes.length === 1 ? selectedIssueTypes : [];
  // "" stands for "applies to all types" (no issue_types)
  const issueTypeOptions: TIssueTypeOption[] = [
    { id: "", name: t("work_item_custom_properties.settings.applies_to_all_types") },
    ...issueTypes.map((type) => ({ id: type.id, name: type.name, logo_props: type.logo_props })),
  ];
  const draft = useDerivationDraft(projectId?.toString(), propertyToUpdate);

  const isUpdating = !!propertyToUpdate;

  const resolved = draft.resolveType(propertyType);
  const isTable = resolved.type === "TABLE";
  const isComplete = isTable ? table.apiColumns !== undefined : draft.isComplete;

  const handleSubmit = async () => {
    const trimmedName = displayName.trim();
    if (!trimmedName || !isComplete) return;
    setIsSubmitting(true);
    try {
      const source = getValueSource(isTable, table.apiColumns, draft);
      if (isUpdating)
        await operationsCallbacks.updateProperty(propertyToUpdate.id, {
          display_name: trimmedName,
          issue_types: issueTypeIds,
          ...source,
        });
      else
        await operationsCallbacks.createProperty({
          name: trimmedName,
          display_name: trimmedName,
          property_type: resolved.type,
          relation_type: resolved.relationType,
          is_multi: resolved.isMulti,
          issue_types: issueTypeIds,
          ...source,
        });
      onClose();
    } catch (error) {
      setToast({
        type: "error",
        title: t("common.error.label"),
        message:
          getSaveErrorMessage(error) ??
          t(
            isUpdating
              ? "work_item_custom_properties.settings.update_error"
              : "work_item_custom_properties.settings.create_error"
          ),
      });
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <form
      className="flex w-full flex-col gap-2 rounded-sm border border-subtle bg-surface-1 p-3"
      onSubmit={(e) => {
        e.preventDefault();
        void handleSubmit();
      }}
    >
      <div className="flex w-full items-center gap-2">
        <Select<TIssueCustomPropertyType>
          getValues={() => [...ISSUE_CUSTOM_PROPERTY_TYPES]}
          value={resolved.type}
          onChange={(value) => {
            if (isOneOf(ISSUE_CUSTOM_PROPERTY_TYPES, value)) setPropertyType(value);
          }}
          getOptionValue={(type) => type}
          getOptionLabel={(type) => t(getPropertyTypeLabelKey(type))}
          getOptionIcon={(type) => <CustomPropertyIcon propertyType={type} className="size-3.5" />}
          showSearch={false}
          pinSelected={false}
          disabled={isUpdating || draft.isTypeDerived}
        >
          <Select.Trigger
            variant="select-md"
            className="w-auto"
            disabled={isUpdating || draft.isTypeDerived}
            prependIcon={
              <CustomPropertyIcon
                propertyType={resolved.type}
                relationType={resolved.relationType}
                className="size-3.5"
              />
            }
          >
            <span className="min-w-0 grow truncate text-left">
              {t(getPropertyTypeLabelKey(resolved.type, resolved.relationType))}
            </span>
          </Select.Trigger>
        </Select>
        <div className="w-full">
          <InputGroup size="md">
            <Input
              type="text"
              size="md"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              placeholder={t("work_item_custom_properties.settings.name_placeholder")}
              aria-label={t("work_item_custom_properties.settings.name_placeholder")}
              // oxlint-disable-next-line jsx_a11y/no-autofocus
              autoFocus
            />
          </InputGroup>
        </div>
        {issueTypes.length > 0 && (
          <Select<TIssueTypeOption>
            multiple
            getValues={() => issueTypeOptions}
            valueIds={issueTypeIds.length > 0 ? issueTypeIds : [""]}
            // picking "All types" clears the others, picking a type clears "All types"
            onChange={(ids) => setIssueTypeIds(issueTypeIds.length > 0 && ids.includes("") ? [] : ids.filter(Boolean))}
            getOptionValue={(option) => option.id}
            getOptionLabel={(option) => option.name}
            getOptionIcon={(option) => (option.logo_props ? <Logo logo={option.logo_props} size={14} /> : undefined)}
            showSearch={false}
            pinSelected={false}
          >
            <Select.Trigger
              variant="select-md"
              className="w-auto max-w-60"
              prependIcon={onlyIssueType ? <Logo logo={onlyIssueType.logo_props} size={14} /> : undefined}
            >
              <span className="min-w-0 grow truncate text-left whitespace-nowrap">
                {selectedIssueTypes.map((type) => type.name).join(", ") ||
                  t("work_item_custom_properties.settings.applies_to_all_types")}
              </span>
            </Select.Trigger>
          </Select>
        )}
        <Button variant="secondary" onClick={onClose} size="xs" stretch="auto" label={t("common.cancel")} />
        <Button
          variant="primary"
          type="submit"
          size="xs"
          stretch="auto"
          loading={isSubmitting}
          disabled={!displayName.trim() || !isComplete}
          label={isUpdating ? t("common.update") : t("common.create")}
        />
      </div>

      {isTable ? (
        <TableColumnsEditor
          columns={table.columns}
          onChange={table.setColumns}
          incomplete={table.apiColumns === undefined}
        />
      ) : (
        <DerivationSettings
          derivation={draft.derivation}
          onDerivationChange={draft.setDerivation}
          lookup={draft.lookup}
          onLookupChange={draft.setLookup}
          rollup={draft.rollup}
          onRollupChange={draft.setRollup}
          formula={draft.formula}
          onFormulaChange={draft.setFormula}
          formulaFactors={draft.formulaFactors}
          rollupFunctions={draft.rollupFunctions}
          sourceProperties={draft.sourceProperties}
        />
      )}
    </form>
  );
});
