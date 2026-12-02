-- Athenadria3D default world (temple at scale 3, gate at z 1.0): the Egyptian temple, its sand and its four fire bowls.
-- The Sun and planets are added at every start by athenadria3d-sky.
CREATE TABLE Entity (id INTEGER PRIMARY KEY);
CREATE TABLE Positionable (entity_id INTEGER PRIMARY KEY, pos_x REAL, pos_y REAL, pos_z REAL, scale REAL, rot_x REAL DEFAULT 0, rot_y REAL DEFAULT 0, rot_z REAL DEFAULT 0, origin_x REAL DEFAULT 0, origin_y REAL DEFAULT 0, origin_z REAL DEFAULT 0, FOREIGN KEY(entity_id) REFERENCES Entity(id));
CREATE TABLE Model (entity_id INTEGER PRIMARY KEY, path TEXT, FOREIGN KEY(entity_id) REFERENCES Entity(id));
CREATE TABLE Light (entity_id INTEGER PRIMARY KEY, color_r REAL, color_g REAL, color_b REAL, FOREIGN KEY(entity_id) REFERENCES Entity(id));
CREATE TABLE RotateMovement ( id INTEGER PRIMARY KEY AUTOINCREMENT, axis_x REAL, axis_y REAL, axis_z REAL, degrees REAL, degrees_per_second REAL );
CREATE TABLE Door ( id INTEGER PRIMARY KEY, entity_id INTEGER, open_movement_id INTEGER, close_movement_id INTEGER, state INTEGER, FOREIGN KEY (entity_id) REFERENCES Entity(id), FOREIGN KEY (open_movement_id) REFERENCES RotateMovement(id), FOREIGN KEY (close_movement_id) REFERENCES RotateMovement(id) );
CREATE TABLE Key ( id INTEGER PRIMARY KEY, entity_id INTEGER, lockable_id INTEGER,turn_movement_id INTEGER, unturn_movement_id INTEGER, state INTEGER, FOREIGN KEY (entity_id) REFERENCES Entity(id), FOREIGN KEY (lockable_id) REFERENCES Entity(id), FOREIGN KEY (turn_movement_id) REFERENCES RotateMovement(id), FOREIGN KEY (unturn_movement_id) REFERENCES RotateMovement(id) );
CREATE TABLE Lock ( entity_id INTEGER PRIMARY KEY, position_x REAL, position_y REAL, position_z REAL, tolerance_x REAL, tolerance_y REAL, tolerance_z REAL, state INTEGER, FOREIGN KEY (entity_id) REFERENCES Entity(id));
CREATE TABLE Parent( id INTEGER PRIMARY KEY, entity_id INTEGER, child_id INTEGER, FOREIGN KEY(entity_id) references Entity(id), FOREIGN KEY(child_id) references Entity(id), UNIQUE(entity_id, child_id));
CREATE TABLE Scriptable( entity_id INTEGER PRIMARY KEY, script TEXT, language INTEGER, FOREIGN KEY(entity_id) references Entity(id));
CREATE TABLE Bootable ( entity_id INTEGER PRIMARY KEY, cmd TEXT,args TEXT, kill_on_exit INTEGER, pid INTEGER, transparent INTEGER, width INTEGER, height INTEGER, boot_on_startup INTEGER, name TEXT, x INTEGER, y INTEGER, FOREIGN KEY (entity_id) REFERENCES Entity(id));
INSERT INTO Entity(id) VALUES (1),(4);
INSERT INTO Model VALUES (1, '/usr/local/share/athenadria3d/world/egyptian_temple.glb');
INSERT INTO Positionable(entity_id,pos_x,pos_y,pos_z,scale) VALUES (1, 0.0, 0.0, -45.95, 3.0);
INSERT INTO Model VALUES (4, '/usr/local/share/athenadria3d/world/ground.obj');
INSERT INTO Positionable(entity_id,pos_x,pos_y,pos_z,scale) VALUES (4, 0.0, -0.15, -30.0, 1.0);
-- the four fire bowls: two at the front gate, two in the sanctuary
INSERT OR REPLACE INTO Entity(id) VALUES (10),(11),(12),(13);
INSERT OR REPLACE INTO Positionable(entity_id,pos_x,pos_y,pos_z,scale) VALUES
  (10, 3.07, 2.64, -5.25, 1.0),
  (11, -2.92, 2.64, -5.25, 1.0),
  (12, -2.33, 3.06, -62.68, 1.0),
  (13, 2.69, 3.06, -62.68, 1.0);
INSERT OR REPLACE INTO Model VALUES
  (10, '/usr/local/share/athenadria3d/world/flame.obj'),
  (11, '/usr/local/share/athenadria3d/world/flame.obj'),
  (12, '/usr/local/share/athenadria3d/world/flame.obj'),
  (13, '/usr/local/share/athenadria3d/world/flame.obj');
INSERT OR REPLACE INTO Light VALUES
  (10, 1.6, 0.85, 0.35), (11, 1.6, 0.85, 0.35),
  (12, 1.6, 0.85, 0.35), (13, 1.6, 0.85, 0.35);

-- six courtyard torches: bronze stands with shadowless flames
INSERT OR REPLACE INTO Entity(id) VALUES (20),(30),(21),(31),(22),(32),(23),(33),(24),(34),(25),(35);
INSERT OR REPLACE INTO Positionable(entity_id,pos_x,pos_y,pos_z,scale) VALUES (20, -9.90, 0.21, -31.70, 1.0);
INSERT OR REPLACE INTO Model VALUES (20, '/usr/local/share/athenadria3d/world/torch_stand.obj');
INSERT OR REPLACE INTO Positionable(entity_id,pos_x,pos_y,pos_z,scale) VALUES (30, -9.90, 1.93, -31.70, 1.0);
INSERT OR REPLACE INTO Model VALUES (30, '/usr/local/share/athenadria3d/world/flame.obj');
INSERT OR REPLACE INTO Positionable(entity_id,pos_x,pos_y,pos_z,scale) VALUES (21, 9.90, 0.21, -31.70, 1.0);
INSERT OR REPLACE INTO Model VALUES (21, '/usr/local/share/athenadria3d/world/torch_stand.obj');
INSERT OR REPLACE INTO Positionable(entity_id,pos_x,pos_y,pos_z,scale) VALUES (31, 9.90, 1.93, -31.70, 1.0);
INSERT OR REPLACE INTO Model VALUES (31, '/usr/local/share/athenadria3d/world/flame.obj');
INSERT OR REPLACE INTO Positionable(entity_id,pos_x,pos_y,pos_z,scale) VALUES (22, -9.90, 0.21, -24.95, 1.0);
INSERT OR REPLACE INTO Model VALUES (22, '/usr/local/share/athenadria3d/world/torch_stand.obj');
INSERT OR REPLACE INTO Positionable(entity_id,pos_x,pos_y,pos_z,scale) VALUES (32, -9.90, 1.93, -24.95, 1.0);
INSERT OR REPLACE INTO Model VALUES (32, '/usr/local/share/athenadria3d/world/flame.obj');
INSERT OR REPLACE INTO Positionable(entity_id,pos_x,pos_y,pos_z,scale) VALUES (23, 9.90, 0.21, -24.95, 1.0);
INSERT OR REPLACE INTO Model VALUES (23, '/usr/local/share/athenadria3d/world/torch_stand.obj');
INSERT OR REPLACE INTO Positionable(entity_id,pos_x,pos_y,pos_z,scale) VALUES (33, 9.90, 1.93, -24.95, 1.0);
INSERT OR REPLACE INTO Model VALUES (33, '/usr/local/share/athenadria3d/world/flame.obj');
INSERT OR REPLACE INTO Positionable(entity_id,pos_x,pos_y,pos_z,scale) VALUES (24, -9.90, 0.21, -18.95, 1.0);
INSERT OR REPLACE INTO Model VALUES (24, '/usr/local/share/athenadria3d/world/torch_stand.obj');
INSERT OR REPLACE INTO Positionable(entity_id,pos_x,pos_y,pos_z,scale) VALUES (34, -9.90, 1.93, -18.95, 1.0);
INSERT OR REPLACE INTO Model VALUES (34, '/usr/local/share/athenadria3d/world/flame.obj');
INSERT OR REPLACE INTO Positionable(entity_id,pos_x,pos_y,pos_z,scale) VALUES (25, 9.90, 0.21, -18.95, 1.0);
INSERT OR REPLACE INTO Model VALUES (25, '/usr/local/share/athenadria3d/world/torch_stand.obj');
INSERT OR REPLACE INTO Positionable(entity_id,pos_x,pos_y,pos_z,scale) VALUES (35, 9.90, 1.93, -18.95, 1.0);
INSERT OR REPLACE INTO Model VALUES (35, '/usr/local/share/athenadria3d/world/flame.obj');
