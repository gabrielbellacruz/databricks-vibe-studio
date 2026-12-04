// Aliases dos tipos gerados de contracts/openapi.yaml (não editar schema.d.ts à mão).
import type { components } from "./schema";

type S = components["schemas"];
export type Problem = S["Problem"];
export type Me = S["Me"];
export type PublicConfig = S["PublicConfig"];
export type Role = S["Role"];
export type Area = S["Area"];
export type AreaCreate = S["AreaCreate"];
export type Template = S["Template"];
export type Project = S["Project"];
export type ProjectCreate = S["ProjectCreate"];
export type ProjectState = S["ProjectState"];
export type ActionId = S["ActionId"];
export type Journey = S["Journey"];
export type JourneyStage = Journey["stages"][number];
export type JourneyAction = Journey["actions"][number];
export type StageStatus = S["StageStatus"];
export type Activity = S["Activity"];
export type Operation = S["Operation"];
export type ApprovalCreate = S["ApprovalCreate"];
export type Deployment = S["Deployment"];
