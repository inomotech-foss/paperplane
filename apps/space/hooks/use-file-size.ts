/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { MAX_FILE_SIZE } from "@plane/constants";
import { useInstance } from "@/hooks/store/use-instance";

export const useFileSize = (): { maxFileSize: number } => {
  const { config } = useInstance();
  return { maxFileSize: config?.file_size_limit ?? MAX_FILE_SIZE };
};
