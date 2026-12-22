/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
// plane imports
import { Logo } from "@plane/blocks/emoji-icon-picker";
import { Select } from "@plane/blocks/select";
import { useTranslation } from "@plane/i18n";
import type { TLogoProps } from "@plane/types";
// hooks
import { useIssueTypes } from "@/hooks/store/use-issue-types";

type TIssueTypeOption = { id: string; name: string; logo_props?: TLogoProps };

/** Stands for "All types", which a property has when it lists none. */
const ALL_TYPES = "";

const getOptionIcon = (option: TIssueTypeOption) =>
  option.logo_props ? <Logo logo={option.logo_props} size={14} /> : undefined;

type TIssueTypesSelectProps = {
  projectId: string | undefined;
  /** The picked types; empty means all types. */
  value: string[];
  onChange: (issueTypeIds: string[]) => void;
};

/** The work item types a custom property applies to. Renders nothing in a project without types. */
export const IssueTypesSelect = observer(function IssueTypesSelect(props: TIssueTypesSelectProps) {
  const { projectId, value, onChange } = props;
  const { t } = useTranslation();
  const { getActiveProjectIssueTypes, getIssueTypeById } = useIssueTypes();
  const issueTypes = getActiveProjectIssueTypes(projectId) ?? [];
  if (issueTypes.length === 0) return null;

  const allTypesLabel = t("work_item_custom_properties.settings.applies_to_all_types");
  const options: TIssueTypeOption[] = [{ id: ALL_TYPES, name: allTypesLabel }, ...issueTypes];
  const selected = value.flatMap((typeId) => getIssueTypeById(typeId) ?? []);

  // picking "All types" clears the others, picking a type clears "All types"
  const handleChange = (ids: string[]) =>
    onChange(value.length > 0 && ids.includes(ALL_TYPES) ? [] : ids.filter((id) => id !== ALL_TYPES));

  return (
    <Select<TIssueTypeOption>
      multiple
      getValues={() => options}
      valueIds={value.length > 0 ? value : [ALL_TYPES]}
      onChange={handleChange}
      getOptionValue={(option) => option.id}
      getOptionLabel={(option) => option.name}
      getOptionIcon={getOptionIcon}
      showSearch={false}
      pinSelected={false}
    >
      <Select.Trigger
        variant="select-md"
        className="w-auto max-w-60"
        prependIcon={selected.length === 1 ? getOptionIcon(selected[0]) : undefined}
      >
        <span className="min-w-0 grow truncate text-left whitespace-nowrap">
          {selected.map((type) => type.name).join(", ") || allTypesLabel}
        </span>
      </Select.Trigger>
    </Select>
  );
});
