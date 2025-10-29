import _ from "lodash";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "../../../../../utils/utils";
import { getPlaceholder } from "../../helpers/get-placeholder-disabled";
import type { InputListComponentType, InputProps } from "../../types";
import { ButtonInputList } from "./components/button-input-list";
import { CursorInput } from "./components/cursor-input";
import { DeleteButtonInputList } from "./components/delete-button-input-list";
import InputGlobalComponent from "../inputGlobalComponent";

export default function InputListComponent({
  value = [""],
  handleOnNewValue,
  disabled,
  editNode = false,
  componentName,
  id,
  placeholder,
  listAddLabel,
  name = "",
  display_name = "",
  nodeClass,
  handleNodeClass,
  nodeId,
}: InputProps<string[], InputListComponentType> & {
  name?: string;
  display_name?: string;
  nodeClass?: any;
  handleNodeClass?: any;
  nodeId?: string;
}): JSX.Element {
  const [_dropdownOpen, setDropdownOpen] = useState<number | null>(null);
  const [focusedIndex, setFocusedIndex] = useState<number | null>(null);
  const [lastLength, setLastLength] = useState(value?.length || 0);
  const inputRef = useRef<HTMLInputElement>(null);
  
  // Normalize value to always be an array
  const normalizedValue = useMemo(() => {
    if (typeof value === "string") {
      return [value];
    }
    if (!Array.isArray(value) || value.length === 0) {
      return [""];
    }
    return value;
  }, [value]);
  
  // Debug logging
  useEffect(() => {
    if (name === 'parameters' || componentName === 'parameters') {
      console.log('🔍 InputListComponent for parameters:', {
        name,
        componentName,
        valueLength: normalizedValue?.length,
        id
      });
    }
  }, [name, componentName, normalizedValue?.length, id]);

  useEffect(() => {
    if (disabled && normalizedValue.length > 0 && normalizedValue[0] !== "") {
      handleOnNewValue({ value: [""] }, { skipSnapshot: true });
    }
  }, [disabled, handleOnNewValue, normalizedValue]);
  
  // Track when items are added to generate unique keys for new items
  useEffect(() => {
    if (normalizedValue?.length > lastLength) {
      setLastLength(normalizedValue.length);
    }
  }, [normalizedValue?.length, lastLength]);

  const handleInputChange = useCallback(
    (index: number, newValue: string) => {
      const currentValue = normalizedValue;
      const newInputList = [...currentValue]; // Create new array to ensure React sees the change
      newInputList[index] = newValue;
      handleOnNewValue({ value: newInputList });
    },
    [normalizedValue, handleOnNewValue],
  );

  // Handler for InputGlobalComponent value changes (for parameters field)
  const handleGlobalVariableValueChange = useCallback(
    (index: number) => (changes: any, options?: any) => {
      const currentValue = normalizedValue;
      const newInputList = [...currentValue]; // Create new array to ensure React sees the change
      const newValue = changes?.value !== undefined ? changes.value : (typeof changes === 'string' ? changes : newInputList[index] || '');
      newInputList[index] = newValue;
      handleOnNewValue({ value: newInputList }, options);
    },
    [normalizedValue, handleOnNewValue],
  );

  const addNewInput = useCallback(
    (e: React.MouseEvent) => {
      e.preventDefault();
      e.stopPropagation();
      const currentValue = normalizedValue;
      const newInputList = [...currentValue, ""]; // Create new array with new item
      console.log('➕ Adding new input. Current length:', currentValue.length, 'New length:', newInputList.length, 'Name:', name, 'ComponentName:', componentName);
      handleOnNewValue({ value: newInputList });
    },
    [normalizedValue, handleOnNewValue, name, componentName],
  );

  const removeInput = useCallback(
    (index: number, e: React.MouseEvent | KeyboardEvent) => {
      e.preventDefault();
      const currentValue = normalizedValue;
      const newInputList = currentValue.filter((_, i) => i !== index);
      // Ensure at least one empty item remains if removing would leave empty
      handleOnNewValue({ value: newInputList.length > 0 ? newInputList : [""] });
      setDropdownOpen(null);
    },
    [normalizedValue, handleOnNewValue],
  );

  // const handleDuplicateInput = useCallback(
  //   (index: number, e: React.MouseEvent | KeyboardEvent) => {
  //     e.preventDefault();
  //     const newInputList = _.cloneDeep(value);
  //     newInputList.splice(index, 0, newInputList[index]);
  //     handleOnNewValue({ value: newInputList });
  //     setDropdownOpen(null);
  //   },
  //   [value, handleOnNewValue],
  // );

  return (
    <div className={cn("relative w-full", editNode && "max-h-52")}>
      {!editNode && !disabled && (
        <ButtonInputList
          index={0}
          addNewInput={addNewInput}
          disabled={disabled}
          editNode={editNode}
          componentName={componentName || ""}
          listAddLabel={listAddLabel || "Add More"}
        />
      )}

      <div className="flex w-full flex-col gap-2">
        {normalizedValue.map((singleValue, index) => {
          // Explicitly check for parameters field - this MUST be consistent for ALL items
          const isParametersFieldForThisItem = name === 'parameters' || componentName === 'parameters';
          
          const itemKey = `${id}_item_${index}_len${normalizedValue.length}`;
          
          // If this is parameters field, ALWAYS use InputGlobalComponent for ALL items
          if (isParametersFieldForThisItem) {
            const hasMultipleItems = normalizedValue.length > 1;
            return (
              <div key={itemKey} className="flex w-full items-center">
                <div className={cn("group relative flex-1 w-full", hasMultipleItems && "pr-10")}>
                  <InputGlobalComponent
                    key={`global-input-${id}-${index}-v${normalizedValue.length}`}
                    display_name={`${display_name || name || 'Parameter'} ${index + 1}`}
                    disabled={disabled}
                    handleOnNewValue={handleGlobalVariableValueChange(index)}
                    value={singleValue || ''}
                    id={`${id}_params_${index}`}
                    load_from_db={false}
                    password={false}
                    allowCustomValue={true}
                    editNode={editNode}
                    placeholder={getPlaceholder(disabled, placeholder) || "Type a value or select variable..."}
                    isToolMode={false}
                  />
                  {hasMultipleItems && (
                    <div className="absolute right-2 top-1/2 -translate-y-1/2 z-10">
                      <DeleteButtonInputList
                        index={index}
                        removeInput={(e) => removeInput(index, e)}
                        disabled={disabled}
                        editNode={editNode}
                        componentName={componentName || ""}
                      />
                    </div>
                  )}
                </div>
              </div>
            );
          }
          
          // For non-parameters fields, use regular CursorInput
          return (
            <div key={itemKey} className="flex w-full items-center">
              <div className="group relative flex-1 w-full">
                <CursorInput
                  ref={index === 0 ? inputRef : null}
                  disabled={disabled}
                  value={singleValue}
                  className={cn(normalizedValue.length > 1 && "pr-10")}
                  placeholder={getPlaceholder(disabled, placeholder)}
                  onChange={(newValue) => handleInputChange(index, newValue)}
                  dataTestId={`${id}_${index}`}
                  editNode={editNode}
                  onFocus={() => setFocusedIndex(index)}
                  onBlur={() => setFocusedIndex(null)}
                />

                {normalizedValue.length > 1 && (
                  <div className="absolute right-2 top-1/2 -translate-y-1/2 z-10">
                    <DeleteButtonInputList
                      index={index}
                      removeInput={(e) => removeInput(index, e)}
                      disabled={disabled}
                      editNode={editNode}
                      componentName={componentName || ""}
                    />
                  </div>
                )}
                {focusedIndex !== index && !disabled && (
                  <div className="pointer-events-none absolute top-1/2 flex w-full -translate-y-1/2">
                    <div
                      className={cn(
                        "flex-1 cursor-text select-text text-nowrap pl-3 text-sm text-muted-foreground truncate-background",
                        normalizedValue.length > 1 ? "mr-10" : "mr-3",
                      )}
                    >
                      <span className="opacity-0">{singleValue}</span>
                    </div>
                  </div>
                )}
              </div>
            </div>
          );
        })}
        {editNode && !disabled && (
          <Button
            unstyled
            onClick={addNewInput}
            className="btn-add-input-list"
            data-testid={`input-list-add-more-${editNode ? "edit" : "view"}`}
          >
            <span className="mr-2 text-lg">+</span> {listAddLabel || "Add More"}
          </Button>
        )}
      </div>
    </div>
  );
}
