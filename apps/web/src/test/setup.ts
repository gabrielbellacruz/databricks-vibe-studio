import "@testing-library/jest-dom/vitest";
import { configure } from "@testing-library/react";

// jsdom não implementa scrollIntoView (usado ao levar o usuário ao espaço de construção).
if (!Element.prototype.scrollIntoView) Element.prototype.scrollIntoView = () => {};

// Runners de CI são mais lentos que a máquina local: findBy*/waitFor esperam até 5 s (padrão: 1 s).
// Não deixa os testes mais lentos quando passam — só dá folga quando a máquina está sobrecarregada.
configure({ asyncUtilTimeout: 5_000 });
