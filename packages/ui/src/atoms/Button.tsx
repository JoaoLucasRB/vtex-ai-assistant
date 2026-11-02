import React from "react";
export function Button(props: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button {...props} className={"cai-button " + (props.className || "")} />
  );
}
