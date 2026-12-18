-- RoomVision AI, migration 0006: more room types for the room setup (living room, bedroom,
-- dining room, kitchen, kids' room, office, hallway). The room type decides which furniture
-- the app offers first; that rule lives in code (app/options.py), not in the database.
ALTER TABLE rooms DROP CONSTRAINT rooms_room_type_check;
ALTER TABLE rooms ADD CONSTRAINT rooms_room_type_check CHECK (room_type IN
    ('living_room', 'bedroom', 'dining_room', 'kitchen', 'kids_room', 'office', 'hallway', 'other'));
