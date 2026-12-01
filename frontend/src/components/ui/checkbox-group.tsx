import { Checkbox } from "@/components/ui/checkbox";

type CheckboxGroupProps<T extends string> = {
  name: string;
  options: ReadonlyArray<{ value: T; label: string }>;
  values: T[];
  disabled?: boolean;
  onChange: (next: T[]) => void;
};

export function CheckboxGroup<T extends string>({
  name,
  options,
  values,
  disabled,
  onChange,
}: CheckboxGroupProps<T>) {
  function toggle(value: T, checked: boolean) {
    if (checked) {
      if (values.includes(value)) return;
      const ordered = options
        .map((o) => o.value)
        .filter((v) => values.includes(v) || v === value);
      onChange(ordered);
    } else {
      onChange(values.filter((v) => v !== value));
    }
  }

  return (
    <div className="flex flex-wrap gap-x-4 gap-y-2">
      {options.map((opt) => {
        const id = `${name}-${opt.value}`;
        const checked = values.includes(opt.value);
        return (
          <label
            key={opt.value}
            htmlFor={id}
            className="inline-flex items-center gap-2 text-sm cursor-pointer select-none"
          >
            <Checkbox
              id={id}
              checked={checked}
              disabled={disabled}
              onCheckedChange={(state) => toggle(opt.value, state === true)}
            />
            {opt.label}
          </label>
        );
      })}
    </div>
  );
}
