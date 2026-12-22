/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Controller, useForm } from "react-hook-form";
// plane internal packages
import { Button } from "@makeplane/propel/components/button";
import { TextArea, TextAreaGroup } from "@makeplane/propel/components/text-area";
import { setToast } from "@plane/blocks/toast";
import type { IFormattedInstanceConfiguration, TInstanceEmbedConfigurationKeys } from "@plane/types";
import { parseOriginList } from "@plane/utils";
// hooks
import { useInstance } from "@/hooks/store";

type Props = {
  config: IFormattedInstanceConfiguration;
};

type EmbedFormValues = Record<TInstanceEmbedConfigurationKeys, string>;

const FIELD = "EXTERNAL_EMBED_ALLOWED_ORIGINS";

export function InstanceEmbedForm(props: Props) {
  const { config } = props;
  // store hooks
  const { updateInstanceConfigurations, managedConfigurationKeys } = useInstance();
  // A key reconciled by the Helm chart is owned by the deploy and shown read-only.
  const isManaged = managedConfigurationKeys.has(FIELD);
  // form data
  const {
    handleSubmit,
    control,
    reset,
    formState: { errors, isDirty, isSubmitting },
  } = useForm<EmbedFormValues>({
    defaultValues: {
      [FIELD]: (config[FIELD] ?? "")
        .split(/[\s,]+/)
        .filter(Boolean)
        .join("\n"),
    },
  });

  const onSubmit = async (formData: EmbedFormValues) => {
    const value = parseOriginList(formData[FIELD]).origins.join("\n");
    try {
      await updateInstanceConfigurations({ [FIELD]: value });
      reset({ [FIELD]: value });
      setToast({
        type: "success",
        title: "Success",
        message: "Allowed sites updated. People see the change after they reload the page.",
      });
    } catch (err) {
      console.error(err);
      setToast({ type: "error", title: "Error", message: "Could not save the allowed sites. Try again." });
    }
  };

  return (
    <div className="space-y-8">
      <div className="flex max-w-xl flex-col gap-1">
        <label htmlFor={FIELD} className="text-13 text-tertiary">
          Allowed sites
        </label>
        <Controller
          control={control}
          name={FIELD}
          rules={{
            validate: (value) => {
              const { invalid } = parseOriginList(value);
              return invalid.length === 0 || `Not a web address: ${invalid.join(", ")}. Start each one with https://.`;
            },
          }}
          render={({ field: { value, onChange, ref } }) => (
            <TextAreaGroup resize="none">
              <TextArea
                size="md"
                surface="field"
                id={FIELD}
                ref={ref}
                value={value}
                onChange={onChange}
                placeholder="https://miro.com"
                rows={5}
                disabled={isManaged}
                aria-invalid={Boolean(errors[FIELD])}
                aria-describedby={`${FIELD}-description`}
              />
            </TextAreaGroup>
          )}
        />
        <div id={`${FIELD}-description`} className="space-y-1 pt-0.5 text-11 text-tertiary">
          {errors[FIELD] && <p className="text-danger-primary">{errors[FIELD].message}</p>}
          {isManaged && <p>Managed by the Helm chart and read-only here. Edit it in your chart values.</p>}
          <p>One per line. Only add sites you trust, because their content runs inside your pages.</p>
          <p>
            For previews of SharePoint and OneDrive files, add https://your-tenant.sharepoint.com and
            https://your-tenant-my.sharepoint.com. Readers sign in with their own Microsoft account.
          </p>
        </div>
      </div>
      <Button
        variant="primary"
        size="md"
        stretch="auto"
        onClick={handleSubmit(onSubmit)}
        loading={isSubmitting}
        disabled={!isDirty || isManaged}
        label={isSubmitting ? "Saving" : "Save changes"}
      />
    </div>
  );
}
