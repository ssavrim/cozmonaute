# Voyager and continual learning for Cozmonaute

Study of 1 December 2026, extended on 2 December for Companion mode.
Base examined: `develop`, commit `74e7c41`.
Status: architecture proposal with a prototype of the pure core; adaptation not validated on a robot.

## Proposed decision

Adapt Voyager's skill library and correction loop to Cozmonaute for Studio and Companion mode. Both modes would
share the skills and their evidence: in Studio, the user states the goal; in Companion mode, the needs and
perceptions motivate the choice of an activity. The intended benefit is to reuse proven methods, then compose them to
handle more complex situations.

Studio would serve as the first validation ground, with explicit goals. Companion mode could then use the qualified
skills autonomously; the choice of new learning goals would come after this use has been validated. This sequencing
does not limit the application of Voyager to Studio.

The verdict is **C — conditional**: the architecture is applicable if each skill has verifiable preconditions, a
success criterion and a history of attempts. The reliability of physical skills remains **M — to be measured**,
according to the [evaluation protocols](../specs/evaluation-protocols.md).

The adaptation would keep Cozmonaute's structured programs and its local controllers. It does not require installing
Minecraft or retraining an LLM.

## How Voyager works

Voyager is a research agent developed for Minecraft. It uses an LLM to produce programs, correct them and grow a
library of know-how, without adjusting the model's weights.
[Authors' presentation](https://voyager.minedojo.org/)

Its architecture has three mechanisms:

1. **Choosing an achievable goal.** An automatic curriculum takes into account the state of the world, the resources
   and the tasks already succeeded or failed to propose the next task.
2. **Retrieving skills.** Successful programs are indexed by a vector representation of their description. The
   relevant skills are retrieved to build a new program.
3. **Correcting attempts.** Environment feedback, execution errors and the critique of an LLM evaluator feed the
   following versions. Skills can be composed with each other.
   [Voyager paper, method](https://arxiv.org/html/2305.16291v2#S2)

The improvement here concerns the accumulated programs and their reuse. It is a case of continual skill learning; it
does not by itself demonstrate a general recursive self-improvement of the learning mechanism. The published results
concern Minecraft and are not a qualification for Cozmo.

## Building blocks already in Cozmonaute

The elements below exist in the base examined. Assembling them into a Voyager-inspired loop is the proposed work.

| Block | State in the code | Adaptation needed |
| --- | --- | --- |
| [LLM planning](../../cozmonaute/llm.py) | Translation of a request into a version 1 JSON program, validation, then launch in `LLMRunner.run`. | Separate proposal from launch; supply relevant skills and the results of previous attempts. |
| [Companion decisions](../../cozmonaute/brain.py) | Choice based on observations, needs, moods, stage and priorities; body discovery under limited conditions. | Connect the selection of qualified skills to this arbitration and record the results of autonomous activities. |
| [Programs](../../cozmonaute/programs.py) | Compilation, step and duration limits, execution tracking and results. | Attach to the program a goal and an evaluator of the expected result. |
| [Motion protection](../../cozmonaute/protection.py) | Arbitration, limits and motion leases through `MotionGate`. | Subject the learned skills to the same checks at every execution. |
| [Memory](../../cozmonaute/memoire.py) | Per-robot memory, events and facts distinguishing observation, deduction and interpretation. | Add a versioned registry of skills and the evidence of their qualification. |
| [Motor learning](../../cozmonaute/apprentissage.py) | Standalone body model of head and arms, under a budget. | Reuse the qualified measurements as experiment results, without confusing a learned sequence with a motor calibration. |
| [Simulator](../simulator.md) | Link, perception and behaviour scenarios without a real robot. | Test the skills' logic; real mechanics require separate trials. |

The current planner imposes a limited vocabulary of actions. A candidate skill must remain expressible in this
vocabulary. A new hardware capability requires its own controller and validation before being proposed to the LLM.

## Target architecture

Both modes would use a shared registry. An already qualified skill could be run after checking its preconditions and
its admissibility in the current mode. The diagram below describes the loop for creating and qualifying candidates,
initially proven in Studio.

```mermaid
flowchart TD
    A[Request in Studio] --> B[Check the context and retrieve skills]
    K[Companion goal and authorised learning session] --> B
    B --> C[Propose a candidate program]
    C --> D[Validate the program and its preconditions]
    D -->|Valid and launch requested| E[Run with the local controllers]
    D -->|Invalid| G[Correct within the remaining budget]
    E --> F[Evaluate the observations and the result]
    F -->|Failure and new attempt allowed| G
    G --> C
    F -->|Success| H[Keep the candidate and its evidence]
    H --> I[Qualify on new situations]
    I -->|Criteria met| J[Skill available for reuse]
    J --> B
```

The LLM decides at the scale of the task. The local controllers keep the management of the motors, telemetry,
timeouts and stopping. Choosing a goal or retrieving a skill is not an authorisation to start a physical activity.
An automatic repetition should be explicitly bounded when the session is launched; exhausting the budget ends the
attempt.

The composition must be validated as a whole: two skills that are acceptable separately can exceed the duration
budget once assembled. For a first prototype, the skills would be developed as explicit programs before compilation,
with no recursive calls between skills at run time.

## Application to Companion mode

Voyager's autonomous curriculum carries over to the Companion's choice of activities: a goal could emerge from the
need to play, from a person being present or from a calm moment favourable to discovering the body. This adaptation
is a proposal for Cozmonaute; Voyager's published experiments remain those of Minecraft. Studio would allow teaching
and experimenting, while the Companion would reuse what has been acquired in everyday situations.

### Three levels of operation

| Level | Proposed role in the Companion |
| --- | --- |
| Immediate local reactions | Handle stop, link loss, edges, battery and interruptions with the existing controllers, without waiting for an LLM reply. |
| Selection of qualified skills | Choose an activity compatible with the needs, the stage, the recent observations and the available resources; recheck its preconditions at launch. |
| Deferred learning | Analyse the traces, propose variants and qualify them before introducing them into the autonomous repertoire. LLM calls stay outside the immediate reaction loop. |

The Companion's decisions would keep arbitrating the priorities. A proposal computed before a change of context would
be discarded or re-evaluated: person gone, cube disconnected, battery become insufficient or activity interrupted. If
the LLM is unavailable, the local behaviours and the qualified skills that can run without it would remain available.

### Autonomous use and learning

A skill qualified in Studio is not automatically admissible in the Companion. Some actions may suit an explicit
request and be unsuitable as an initiative of the robot. The registry should specify the permitted modes of use, the
triggering circumstances and the repetition limits.

Enabling the Companion would give access to its qualified autonomous repertoire. Trials of new physical variants
would fall under a separate, bounded learning scope. The schedule would respect birth, rest and ongoing interactions;
a learning goal could be deferred or abandoned.

The Companion could for example learn to space out its invitations to play and to select variants according to the
observed feedback. The absence of a response would remain ambiguous and would not justify more insistence. The
criterion would aim at an appropriate interaction, with limits on solicitation, rather than the maximum attention
span obtained. Subjective quality would still require human feedback.

## Proposed skill registry

A skill represents a method for reaching a goal under certain conditions. A simple transcript of a conversation is not
enough to reproduce or qualify it.

| Information | Use |
| --- | --- |
| Identifier, version and description | Retrieve the skill and go back to a previous version. |
| Goal | Define what the execution must achieve. |
| Structured program | Reproduce the actions with the existing compiler. |
| Preconditions | Check the necessary resources, connection and observations. |
| Permitted modes and triggers | Distinguish an explicit request in Studio, a Companion initiative and a learning session; specify the repetition limits. |
| Evaluator and version of its criteria | Distinguish a command that was executed from a goal that was reached. |
| Dependencies and versions | Revalidate a composition when one of its blocks changes. |
| Attempts and origin of the evidence | Separate replayed traces, simulation and real robot. |
| Measurements and context | Keep successes, failures, durations and conditions of use. |
| Status and reason | Distinguish candidate, in qualification, acquired, suspended and rejected. |

A success adds a candidate; it is not enough to declare a skill acquired. A qualification obtained only in simulation
does not make the skill available as a qualified physical skill. A change of controller, dependency or preconditions
may require a new qualification.

The first search could use the descriptions and explicit filters on the preconditions. A vector search, like
Voyager's, would be added if the size of the catalogue and the relevance measurements justify it. A separate vector
database is therefore not a prerequisite for the prototype.

## Proposed example with a person and a cube

Requested goal: "Invite a person to play with a cube." The prototype could compose the following steps: check the
camera and the selected cube, look for a face, greet, light up the cube, invite the person to tap it and wait for the
tap.

If no face is detected, the result is "person not found", along with the observations of the attempt. The LLM may
propose a different search within the existing limits. It cannot turn this absence of observation into a claim of
presence, nor extend the session indefinitely.

Three results must stay distinct:

- **Execution finished**: the planned steps ran without error.
- **Interaction observed**: a face was detected, then a tap was received on the expected cube within the attempt
  window. The absence of a tap may also correspond to the person's choice not to take part.
- **Quality of the interaction**: the person judges the invitation understandable and pleasant. This feedback
  complements the robot's events; it cannot be deduced from their presence alone.

This example uses one connected cube. It does not depend on the resolution of the work on connecting the three cubes
simultaneously, nor on a change to the Memory game.

In the Companion, the same skill could be chosen when a person is observed, a cube is available and the need to play
motivates an invitation. Its launch would also depend on the robot's availability and on the delays between
solicitations. The library and the results would be shared by both modes; the triggering and the admissibility of the
activity would change.

## Prototype evaluation

The criteria would be defined before optimisation and versioned with the corpus, following the rules of the
[existing protocols](../specs/evaluation-protocols.md). The LLM may analyse a failure and propose a correction; the
criteria that decide promotion remain independent of the candidate programs.

The initial proposal is a corpus of 20 requests to develop the loop and a separate batch of 20 requests for the final
evaluation. These numbers are a starting point to be reviewed before the trials, not a statistical justification of
reliability. The final batch would not be fed back to the generator during optimisation; using it to correct a
version requires building a new independent evaluation.

| Dimension | Proposed measure |
| --- | --- |
| Planning | Proportion of feasible requests producing a valid program that matches the goal. |
| Capability limits | Proportion of impossible requests correctly refused or reformulated. |
| Observable success | Evaluator results, distinct from execution statuses alone. |
| Correction | Gain over the first proposal and over the current planner, at the same budget. |
| Reuse | Relevance of the retrieved skills and success on new situations. |
| Interruptions | Stop, disconnection or lost precondition with no automatic restart after the interruption. |
| Companion arbitration | Activity consistent with the needs and the context; local priorities kept during planning and execution. |
| Autonomous use | Respect for the permitted modes and the solicitation limits; rejection of a skill reserved for an explicit request. |
| Operation without an LLM | Local reactions available and rejection of a proposal made stale by a change of context. |
| Cost and delay | Number of calls, tokens consumed, response time and number of physical trials. |

A first physical qualification would aim at a few interactions without moving the wheels. It would examine the
sounds, the head, the arm and the cube events, with a person present. Travel and manipulation would come with their
own protocols. The simulator scores would not allow conclusions on friction, the precision of a push or the
perceptible quality of a real movement.

The main difficulties are the quality of the observations, the cost of the attempts and generalisation: a method that
works in one layout can fail after the robot is moved or the lighting changes. Comparisons should therefore keep the
context and also test different situations.

## Proposed implementation steps

1. **Trace the requests and results in Studio.** Separate proposal from launch, record the program, the useful
   observations and the verdict. Establish the baseline with the current planner.
2. **Add the registry and skill retrieval.** Keep the candidates, their versions and their evidence. Check reuse and
   the invalidation of dependencies on traces and in simulation.
3. **Add bounded correction.** Give the LLM the relevant errors and observations; compare the new proposals at a fixed
   budget, then qualify a few skills on a robot.
4. **Connect the Companion to the qualified skills.** Reuse the shared registry with autonomous admissibility rules,
   the arbitration of needs and the handling of interruptions.
5. **Introduce a limited curriculum.** Propose goals compatible with the stage, the resources and the qualified
   skills. The first prototype would remain guided by the user; autonomous learning would notably respect birth and
   the periods when the Companion is not active.

The interface can stay centred on the natural-language request, with a proposal, a launch and an understandable
result. The details of learning and the evidence would belong to a secondary view, to preserve the simplification of
Studio that is wanted.

Memory would keep the distinction between observed facts and the assistant's interpretations. The data sent to the LLM
engine should be limited to the necessary context, respecting the rules on
[memory and privacy](memory-assistant.md) already planned for remote assistants.

## Scope of the current variant

This study is a research lead outside the product. The current variant provides no registry of generated skills, no
trial runner and no continual-learning prototype. Studio only keeps the validated proposals and the user's creations,
with the shared protection and Stop.

## Place of the other methods

| Method | Possible place in Cozmonaute |
| --- | --- |
| [Reflexion](https://arxiv.org/abs/2303.11366) | Store lessons drawn from a task's feedback, in addition to the Voyager-inspired program registry. |
| [GEPA](https://arxiv.org/abs/2507.19457) | Later, optimise the planning instructions from the traces, with an independent evaluation. |
| [SafeOpt](https://arxiv.org/abs/1602.04450) | Study separately the choice of motor tuning trials, under the model's assumptions and the local constraints. |
| [Darwin Gödel Machine](https://arxiv.org/abs/2505.22954) | Later, study software changes evaluated in an isolated branch; this work goes beyond the skill registry. |

The proposed first step remains the guided loop in Studio, serving a learning engine shared with the Companion.
Autonomous use of qualified skills, the choice of new experiments and the evolution of the software have separate
acceptance criteria.

## Sources

- Wang et al., [Voyager An Open Ended Embodied Agent with Large Language Models](https://arxiv.org/abs/2305.16291),
  research paper and [detailed version](https://arxiv.org/html/2305.16291v2).
- Voyager authors, [project presentation](https://voyager.minedojo.org/) and
  [MineDojo Voyager source code](https://github.com/MineDojo/Voyager). The published implementation targets
  Minecraft.
- Shinn et al., [Reflexion](https://arxiv.org/abs/2303.11366).
- Agrawal et al., [GEPA](https://arxiv.org/abs/2507.19457).
- Berkenkamp et al., [Bayesian Optimization with Safety Constraints](https://arxiv.org/abs/1602.04450).
- Zhang et al., [Darwin Gödel Machine](https://arxiv.org/abs/2505.22954).
