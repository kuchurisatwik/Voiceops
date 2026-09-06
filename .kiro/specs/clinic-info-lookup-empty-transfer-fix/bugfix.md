# Bugfix Requirements Document

## Introduction

The voice receptionist agent transfers callers to a human (or says it "could not retrieve"
the information) when asked basic questions that the configured knowledge base can answer,
such as "What is the clinic name?" or "What dental services do you offer?".

In a live run, the agent had a knowledge base attached (startup log showed `kb=yes`), called
the `lookup_clinic_info` tool, received an empty result set (no exception was raised), and then
immediately called `transfer_to_human`. The empty lookup result is what drives the deflection:
the tool returns the instruction "No specific information found. Offer to take a message or
transfer to a human," and the agent follows it.

The impact is that callers cannot get grounded answers to routine questions the clinic knowledge
base actually contains, so the agent hands off to staff far more often than it should. This
undermines the core value of the receptionist. The correct behavior is for the agent to answer
from the knowledge base whenever that base contains relevant content, and to transfer only when
the caller asks for a person or the question is genuinely outside the knowledge base.

Note on scope: this document defines the required behavior only. The underlying cause (for
example knowledge retrieval returning zero chunks for questions the base covers, and/or the
empty-result fallback being too aggressive) will be investigated and pinned down during the
design phase.

## Bug Analysis

### Current Behavior (Defect)

What currently happens when a caller asks a question the knowledge base can answer.

1.1 WHEN a caller asks for the clinic name AND the configured knowledge base contains the clinic name THEN the system returns no matching knowledge content and the agent transfers the caller to a human.

1.2 WHEN a caller asks which dental services are offered AND the configured knowledge base contains the services list THEN the system returns no matching knowledge content and the agent transfers the caller to a human.

1.3 WHEN a knowledge base is configured and populated AND a caller asks a knowledge-style question the base covers (hours, services, pricing, insurance, location, policies) THEN the knowledge lookup returns zero results and the agent deflects (transfer to a human or take a message) on the first attempt instead of answering.

1.4 WHEN the knowledge lookup returns zero results for a covered question THEN the agent reports that it "could not retrieve" the information and treats it as unavailable, even though the information exists in the configured knowledge base.

### Expected Behavior (Correct)

What should happen instead.

2.1 WHEN a caller asks for the clinic name AND the configured knowledge base contains the clinic name THEN the system SHALL return the relevant knowledge content so the agent answers with the clinic name instead of transferring.

2.2 WHEN a caller asks which dental services are offered AND the configured knowledge base contains the services list THEN the system SHALL return the relevant knowledge content so the agent answers with the services instead of transferring.

2.3 WHEN a knowledge base is configured and populated AND a caller asks a knowledge-style question the base covers (hours, services, pricing, insurance, location, policies) THEN the system SHALL retrieve and return the matching content so the agent answers the caller.

2.4 WHEN relevant content is successfully retrieved for a caller's question THEN the agent SHALL answer from that content and SHALL NOT transfer the caller solely because of a prior empty lookup.

### Unchanged Behavior (Regression Prevention)

Existing behavior that must be preserved.

3.1 WHEN a caller explicitly asks to speak to a person or human THEN the agent SHALL CONTINUE TO transfer the caller to a human.

3.2 WHEN a caller asks about something that is genuinely absent from the configured knowledge base THEN the agent SHALL CONTINUE TO offer to take a message or transfer to a human rather than inventing an answer.

3.3 WHEN no knowledge base is configured for the agent THEN the agent SHALL CONTINUE TO respond that no knowledge base is configured and offer to transfer.

3.4 WHEN a knowledge lookup is performed THEN retrieval SHALL CONTINUE TO be scoped to the caller's organization and knowledge base so that no content from another tenant or knowledge base is returned.

3.5 WHEN a caller utterance is not a knowledge-style question (for example "okay" or "yes please") THEN the system SHALL CONTINUE TO skip knowledge retrieval.

3.6 WHEN the knowledge search backend genuinely fails or is unreachable THEN the agent SHALL CONTINUE TO handle the error gracefully and keep the call alive by offering to take a message or transfer.
