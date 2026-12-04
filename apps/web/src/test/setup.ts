import "@testing-library/jest-dom/vitest";

// jsdom não implementa scrollIntoView (usado ao levar o usuário ao espaço de construção).
if (!Element.prototype.scrollIntoView) Element.prototype.scrollIntoView = () => {};
