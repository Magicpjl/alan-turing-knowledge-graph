MATCH (n) DETACH DELETE n;

CREATE
(turing:Person {name:'Alan Turing', born:1912, died:1954, description:'British mathematician, logician, and computer scientist'}),
(church:Person {name:'Alonzo Church', description:'Mathematician and logician, doctoral advisor of Alan Turing'}),
(vonneumann:Person {name:'John von Neumann', description:'Mathematician who contributed to computer architecture'}),
(cambridge:Institution {name:'University of Cambridge', type:'University'}),
(princeton:Institution {name:'Princeton University', type:'University'}),
(bletchley:Institution {name:'Bletchley Park', type:'Research Center'}),
(tm:Concept {name:'Turing Machine', field:'Theory of Computation'}),
(tt:Concept {name:'Turing Test', field:'Artificial Intelligence'}),
(ct:Concept {name:'Computability Theory', field:'Computer Science'}),
(enigma:Event {name:'Enigma Decryption', period:'World War II'}),
(ww2:Event {name:'World War II'}),
(obe:Award {name:'OBE', full_name:'Officer of the Order of the British Empire'}),

(turing)-[:STUDIED_AT]->(cambridge),
(turing)-[:STUDIED_AT]->(princeton),
(turing)-[:WORKED_AT]->(bletchley),
(turing)-[:PROPOSED]->(tm),
(turing)-[:PROPOSED]->(tt),
(turing)-[:CONTRIBUTED_TO]->(ct),
(turing)-[:CONTRIBUTED_TO]->(enigma),
(turing)-[:CONTRIBUTED_TO]->(ww2),
(turing)-[:AWARDED]->(obe),

(church)-[:RELATED_TO]->(ct),
(church)-[:MENTORED]->(turing),
(vonneumann)-[:RELATED_TO]->(ct),
(tm)-[:RELATED_TO]->(ct),
(tt)-[:RELATED_TO]->(tm),
(enigma)-[:RELATED_TO]->(ww2);
