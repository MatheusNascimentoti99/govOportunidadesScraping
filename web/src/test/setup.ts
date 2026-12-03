import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

afterEach(() => {
  cleanup();
});

function isMainDetailsSummary(target: EventTarget | null): target is HTMLElement {
  if (!(target instanceof HTMLElement) || target.tagName !== "SUMMARY") {
    return false;
  }
  const parent = target.parentElement;
  return (
    parent instanceof HTMLDetailsElement &&
    Array.from(parent.children).find((child) => child.tagName === "SUMMARY") === target
  );
}

function handleSummaryActivationKey(event: KeyboardEvent, expectedKey: string) {
  if (!event.defaultPrevented && event.key === expectedKey && isMainDetailsSummary(event.target)) {
    event.preventDefault();
    event.target.click();
  }
}

window.addEventListener("keydown", (event) => handleSummaryActivationKey(event, "Enter"));
window.addEventListener("keyup", (event) => handleSummaryActivationKey(event, " "));
