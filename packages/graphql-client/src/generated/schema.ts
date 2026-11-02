export type Maybe<T> = T | null;
export type InputMaybe<T> = Maybe<T>;
export type Exact<T extends { [key: string]: unknown }> = { [K in keyof T]: T[K] };
export type MakeOptional<T, K extends keyof T> = Omit<T, K> & { [SubKey in K]?: Maybe<T[SubKey]> };
export type MakeMaybe<T, K extends keyof T> = Omit<T, K> & { [SubKey in K]: Maybe<T[SubKey]> };
export type MakeEmpty<T extends { [key: string]: unknown }, K extends keyof T> = { [_ in K]?: never };
export type Incremental<T> = T | { [P in keyof T]?: P extends ' $fragmentName' | '__typename' ? T[P] : never };
/** All built-in and custom scalars, mapped to their actual values */
export type Scalars = {
  ID: { input: string; output: string; }
  String: { input: string; output: string; }
  Boolean: { input: boolean; output: boolean; }
  Int: { input: number; output: number; }
  Float: { input: number; output: number; }
  /** Date with time (isoformat) */
  DateTime: { input: any; output: any; }
  /** The `JSON` scalar type represents JSON values as specified by [ECMA-404](https://ecma-international.org/wp-content/uploads/ECMA-404_2nd_edition_december_2017.pdf). */
  JSON: { input: unknown; output: unknown; }
};

export type Mutation = {
  __typename?: 'Mutation';
  applyWrite: Scalars['JSON']['output'];
  cancelAudit: Scalars['JSON']['output'];
  configureCollection: Scalars['JSON']['output'];
  deleteAccount: Scalars['JSON']['output'];
  exportAudit: Scalars['String']['output'];
  previewWrite: Scalars['JSON']['output'];
  review: Scalars['JSON']['output'];
  saveProfile: Scalars['JSON']['output'];
  saveSettings: Scalars['JSON']['output'];
  sendMessage: Scalars['JSON']['output'];
  startAudit: Scalars['JSON']['output'];
};


export type MutationApplyWriteArgs = {
  confirmedValue: Scalars['String']['input'];
  id: Scalars['String']['input'];
};


export type MutationCancelAuditArgs = {
  id: Scalars['String']['input'];
};


export type MutationConfigureCollectionArgs = {
  enabled: Scalars['Boolean']['input'];
  parameters?: InputMaybe<Scalars['JSON']['input']>;
  productIds: Array<Scalars['String']['input']>;
};


export type MutationDeleteAccountArgs = {
  confirmedAccount: Scalars['String']['input'];
};


export type MutationExportAuditArgs = {
  format: Scalars['String']['input'];
  id: Scalars['String']['input'];
};


export type MutationPreviewWriteArgs = {
  auditId: Scalars['String']['input'];
  findingId: Scalars['String']['input'];
};


export type MutationReviewArgs = {
  adjusted?: InputMaybe<Scalars['String']['input']>;
  auditId: Scalars['String']['input'];
  decision: Scalars['String']['input'];
  findingId: Scalars['String']['input'];
};


export type MutationSaveProfileArgs = {
  profile: Scalars['JSON']['input'];
};


export type MutationSaveSettingsArgs = {
  settings: Scalars['JSON']['input'];
};


export type MutationSendMessageArgs = {
  clientMessageId?: InputMaybe<Scalars['String']['input']>;
  message: Scalars['String']['input'];
};


export type MutationStartAuditArgs = {
  analyses?: InputMaybe<Array<Scalars['String']['input']>>;
  idempotencyKey: Scalars['String']['input'];
  parameters?: InputMaybe<Scalars['JSON']['input']>;
  productIds: Array<Scalars['String']['input']>;
};

export type Progress = {
  __typename?: 'Progress';
  auditProgress: Scalars['JSON']['output'];
};


export type ProgressAuditProgressArgs = {
  id: Scalars['String']['input'];
};

export type Query = {
  __typename?: 'Query';
  analysisAvailability: Scalars['JSON']['output'];
  audit: Scalars['JSON']['output'];
  audits: Scalars['JSON']['output'];
  categories: Scalars['JSON']['output'];
  collectionSchedule: Scalars['JSON']['output'];
  configuration: Scalars['JSON']['output'];
  conversations: Scalars['JSON']['output'];
  diagnosticEvents: Scalars['JSON']['output'];
  product: Scalars['JSON']['output'];
  reviews: Scalars['JSON']['output'];
  session: Scalars['JSON']['output'];
};


export type QueryAuditArgs = {
  id: Scalars['String']['input'];
};


export type QueryAuditsArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  first?: Scalars['Int']['input'];
  summaryOnly?: Scalars['Boolean']['input'];
};


export type QueryDiagnosticEventsArgs = {
  after?: InputMaybe<Scalars['String']['input']>;
  auditId?: InputMaybe<Scalars['String']['input']>;
  errorCode?: InputMaybe<Scalars['String']['input']>;
  first?: Scalars['Int']['input'];
  productId?: InputMaybe<Scalars['String']['input']>;
  severity?: InputMaybe<Scalars['String']['input']>;
  since?: InputMaybe<Scalars['DateTime']['input']>;
  until?: InputMaybe<Scalars['DateTime']['input']>;
};


export type QueryProductArgs = {
  id: Scalars['String']['input'];
};


export type QueryReviewsArgs = {
  auditId: Scalars['String']['input'];
};

export type SessionQueryVariables = Exact<{ [key: string]: never; }>;


export type SessionQuery = { __typename?: 'Query', session: unknown };

export type AuditsQueryVariables = Exact<{
  after?: InputMaybe<Scalars['String']['input']>;
  first?: Scalars['Int']['input'];
}>;


export type AuditsQuery = { __typename?: 'Query', audits: unknown };

export type AuditHistoryQueryVariables = Exact<{
  after?: InputMaybe<Scalars['String']['input']>;
}>;


export type AuditHistoryQuery = { __typename?: 'Query', audits: unknown };

export type AuditQueryVariables = Exact<{
  id: Scalars['String']['input'];
}>;


export type AuditQuery = { __typename?: 'Query', audit: unknown };

export type ProductQueryVariables = Exact<{
  id: Scalars['String']['input'];
}>;


export type ProductQuery = { __typename?: 'Query', product: unknown };

export type ConfigurationQueryVariables = Exact<{ [key: string]: never; }>;


export type ConfigurationQuery = { __typename?: 'Query', configuration: unknown };

export type CategoriesQueryVariables = Exact<{ [key: string]: never; }>;


export type CategoriesQuery = { __typename?: 'Query', categories: unknown };

export type ReviewsQueryVariables = Exact<{
  auditId: Scalars['String']['input'];
}>;


export type ReviewsQuery = { __typename?: 'Query', reviews: unknown };

export type ConversationsQueryVariables = Exact<{ [key: string]: never; }>;


export type ConversationsQuery = { __typename?: 'Query', conversations: unknown };

export type StartAuditMutationVariables = Exact<{
  productIds: Array<Scalars['String']['input']> | Scalars['String']['input'];
  idempotencyKey: Scalars['String']['input'];
}>;


export type StartAuditMutation = { __typename?: 'Mutation', startAudit: unknown };

export type CancelAuditMutationVariables = Exact<{
  id: Scalars['String']['input'];
}>;


export type CancelAuditMutation = { __typename?: 'Mutation', cancelAudit: unknown };

export type ReviewMutationVariables = Exact<{
  auditId: Scalars['String']['input'];
  findingId: Scalars['String']['input'];
  decision: Scalars['String']['input'];
  adjusted?: InputMaybe<Scalars['String']['input']>;
}>;


export type ReviewMutation = { __typename?: 'Mutation', review: unknown };

export type ExportAuditMutationVariables = Exact<{
  id: Scalars['String']['input'];
  format: Scalars['String']['input'];
}>;


export type ExportAuditMutation = { __typename?: 'Mutation', exportAudit: string };

export type SendMessageMutationVariables = Exact<{
  message: Scalars['String']['input'];
  clientMessageId?: InputMaybe<Scalars['String']['input']>;
}>;


export type SendMessageMutation = { __typename?: 'Mutation', sendMessage: unknown };

export type SaveProfileMutationVariables = Exact<{
  profile: Scalars['JSON']['input'];
}>;


export type SaveProfileMutation = { __typename?: 'Mutation', saveProfile: unknown };

export type SaveSettingsMutationVariables = Exact<{
  settings: Scalars['JSON']['input'];
}>;


export type SaveSettingsMutation = { __typename?: 'Mutation', saveSettings: unknown };

export type PreviewWriteMutationVariables = Exact<{
  auditId: Scalars['String']['input'];
  findingId: Scalars['String']['input'];
}>;


export type PreviewWriteMutation = { __typename?: 'Mutation', previewWrite: unknown };

export type ApplyWriteMutationVariables = Exact<{
  id: Scalars['String']['input'];
  confirmedValue: Scalars['String']['input'];
}>;


export type ApplyWriteMutation = { __typename?: 'Mutation', applyWrite: unknown };

export type AuditProgressSubscriptionVariables = Exact<{
  id: Scalars['String']['input'];
}>;


export type AuditProgressSubscription = { __typename?: 'Progress', auditProgress: unknown };
