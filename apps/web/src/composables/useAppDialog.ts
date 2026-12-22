import { onScopeDispose, shallowRef } from "vue";

interface DialogOptions {
  title: string;
  message?: string;
  confirmLabel: string;
  danger?: boolean;
  notice?: boolean;
  fields?: { label: string; initial?: string; maxLength?: number; number?: boolean; optional?: boolean }[];
  submit?: (values: string[]) => Promise<string | void>;
}

interface DialogRequest extends DialogOptions {
  finish: (values: string[] | null) => void;
}

export const dialogRequest = shallowRef<DialogRequest>();

export function useAppDialog() {
  let owned: DialogRequest | undefined;
  onScopeDispose(() => owned?.finish(null));

  return (options: DialogOptions) => new Promise<string[] | null>(resolve => {
    if (dialogRequest.value) return resolve(null);
    owned = {
      ...options,
      finish(values) {
        if (dialogRequest.value !== this) return;
        dialogRequest.value = owned = undefined;
        resolve(values);
      },
    };
    dialogRequest.value = owned;
  });
}
