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

window.addEventListener("keydown", (event) => {
  if (!event.defaultPrevented && event.key === "Enter" && isMainDetailsSummary(event.target)) {
    event.preventDefault();
    event.target.click();
  }
});

window.addEventListener("keyup", (event) => {
  if (!event.defaultPrevented && event.key === " " && isMainDetailsSummary(event.target)) {
    event.preventDefault();
    event.target.click();
  }
});
