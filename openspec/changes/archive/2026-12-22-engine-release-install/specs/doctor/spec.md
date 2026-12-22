# Spec Delta

## ADDED Requirements

### Requirement: The doctor reads release.json
In the instance area the doctor SHALL report the instance's
`release.json`: red when it is not valid, naming the file and saying the
gate falls back to the folder beside the engine; per adopted product,
green when `<opt>/<product>/current` points at the adopted version, red
when it points elsewhere or at nothing, with the adopt command as the fix,
and amber when the product runs from a `dev` checkout, with the command
that ends it. With no `release.json` it SHALL say nothing.

#### Scenario: Current moved by hand
- **WHEN** `release.json` adopts pets 0.1.0 and `current` points at 0.0.9
- **THEN** the doctor is red for pets, with `adopt.py pets 0.1.0` as the fix

#### Scenario: A checkout on purpose
- **WHEN** the cast's entry names a `dev` checkout
- **THEN** the doctor is amber for the cast, with `adopt.py cast --no-dev`
  as the fix

### Requirement: The doctor finds an adopted product still run from its checkout
For each product `release.json` adopts with no `dev` checkout, the doctor
SHALL be red when anything still resolves into that product's source
checkout, listing what. The fix SHALL name the install to point them at,
and the `--dev` command for running the checkout on purpose.

#### Scenario: Units not re-rendered after the switch
- **WHEN** the engine is adopted and `retinue-spend.service` still runs a
  script from the engine checkout
- **THEN** the doctor is red for the engine and names that unit

#### Scenario: A unit of another program
- **WHEN** a unit that is not one of the product's names the checkout
- **THEN** the doctor ignores it

### Requirement: What the doctor checks for a product's checkout
The doctor SHALL look at the product's systemd units, the instance's `bin`
link, the instance's and agents' skill links and `@` imports,
instance.json's `cast`, the gate folder the engine uses, and the engine the
doctor itself runs from.

#### Scenario: A cast still read from its checkout
- **WHEN** the cast is adopted and instance.json's `cast` names the cast
  checkout
- **THEN** the doctor is red for the cast and names instance.json

### Requirement: A dev checkout is reported once
With a product's `dev` checkout set, the amber release row SHALL be the
only report about it.

#### Scenario: Running the checkout on purpose
- **WHEN** the engine's entry names a `dev` checkout and units point into it
- **THEN** the doctor shows only the amber release row
