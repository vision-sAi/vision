package com.vision.remote.core

import org.junit.Assert.assertEquals
import org.junit.Test

class DictatedTest {
    @Test fun `words keep a space from what they land between`() {
        assertEquals("milk", spaced("milk", null, null))
        assertEquals(" milk", spaced("milk", 'y', null))
        assertEquals("milk ", spaced("milk", null, 't'))
        assertEquals(" milk ", spaced("milk", 'y', 't'))
        assertEquals("milk", spaced("milk", ' ', '\n'))
        assertEquals(" milk", spaced("milk", 'y', '.'))
    }
}
