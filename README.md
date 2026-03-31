# Alan Turing Knowledge Graph

A course assignment project based on Neo4j and Python, adapted from the official Neo4j Python example application.

## Project Overview

This project builds a small knowledge graph about **Alan Turing**, including:

- People
- Institutions
- Concepts
- Events
- Awards

The graph models Alan Turing's education, work experience, scientific contributions, and historical connections.

## Tech Stack

- Neo4j
- Python
- Flask
- FastAPI
- Neo4j Python Driver

## Project Structure

```text
.
├── data/
│   └── turing.cypher
├── docs/
│   └── .gitkeep
├── scripts/
│   └── import_turing.sh
├── static/
│   └── index.html
├── movies_async.py
├── movies_sync.py
├── README.md
└── .gitignore
```

## Graph Entities

- Person: Alan Turing, Alonzo Church, John von Neumann
- Institution: University of Cambridge, Princeton University, Bletchley Park
- Concept: Turing Machine, Turing Test, Computability Theory
- Event: Enigma Decryption, World War II
- Award: OBE

## Graph Relations

- STUDIED_AT
- WORKED_AT
- PROPOSED
- CONTRIBUTED_TO
- AWARDED
- RELATED_TO
- MENTORED

## How to Run

### 1. Start Neo4j

Make sure Neo4j is running locally and Bolt is enabled.

### 2. Import the graph

```bash
export NEO4J_URI=bolt://localhost:7687
export NEO4J_USERNAME=neo4j
export NEO4J_PASSWORD=your_password
./scripts/import_turing.sh
```

### 3. Run the Python project

Install dependencies, then start either the sync Flask app or the async FastAPI app.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-sync.txt
python movies_sync.py
```

Or:

```bash
pip install -r requirements-async.txt
python movies_async.py
```

If you prefer explicit Neo4j settings for the app:

```bash
export NEO4J_URI=bolt://localhost:7687
export NEO4J_USER=neo4j
export NEO4J_PASSWORD=your_password
export NEO4J_DATABASE=neo4j
python movies_sync.py
```

## Assignment Note

This repository is prepared for the course assignment:
Personal Assignment 01: Build a Knowledge Graph

## Deliverables

- GitHub repository URL
- Screenshot/photo of the constructed Alan Turing knowledge graph
