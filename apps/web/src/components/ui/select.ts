export type AppSelectValue = string | number;

export interface AppSelectOption {
  value: AppSelectValue;
  label: string;
  disabled?: boolean;
}
