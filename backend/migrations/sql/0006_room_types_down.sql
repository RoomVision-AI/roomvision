UPDATE rooms SET room_type = 'other' WHERE room_type NOT IN ('living_room', 'bedroom', 'other');
ALTER TABLE rooms DROP CONSTRAINT rooms_room_type_check;
ALTER TABLE rooms ADD CONSTRAINT rooms_room_type_check CHECK (room_type IN ('living_room', 'bedroom', 'other'));
