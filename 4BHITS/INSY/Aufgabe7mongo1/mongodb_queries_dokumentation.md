# MongoDB Queries – Restaurants Collection

## 1. Dateiübertragung und SSH-Verbindung (Windows -> Debian-Server)
```powershell
scp .\Downloads\restaurants.zip frit@<IP>:/home/frit/
ssh frit@<IP>
```
```bash
PS C:\Users\Adrian-LOQ> scp .\Downloads\restaurants.zip frit@<IP>:/home/frit/
frit@<IP>'s password:
restaurants.zip                                                                       100%  257KB   2.8MB/s   00:00
PS C:\Users\Adrian-LOQ> ssh frit@<IP>
frit@<IP>'s password:
Linux ServerDesHomes 6.12.117+deb13-amd64 #1 SMP PREEMPT_DYNAMIC Debian 6.12.117-1 (2026-11-12) x86_64

The programs included with the Debian GNU/Linux system are free software;
the exact distribution terms for each program are described in the
individual files in /usr/share/doc/*/copyright.

Debian GNU/Linux comes with ABSOLUTELY NO WARRANTY, to the extent
permitted by applicable law.
Last login: Tue Dec  1 20:46:20 2026 from <IP>
frit@ServerDesHomes:~$ su -
Password:
root@ServerDesHomes:~#
```

## 2. Arbeitsbereich vorbereiten, ZIP entpacken und Daten in MongoDB importieren
```bash
cd /home/frit/SCHULE/INSYmongo/
apt install unzip
unzip restaurants.zip
mongoimport --db restaurantdb --collection restaurants --file restaurants.json
```
```bash
root@ServerDesHomes:~# cd /home/frit/SCHULE/INSYmongo/
root@ServerDesHomes:/home/frit/SCHULE/INSYmongo# unzip restaurants.zip
Archive:  restaurants.zip
  inflating: restaurants.json
root@ServerDesHomes:/home/frit/SCHULE/INSYmongo# mongoimport --db restaurantdb --collection restaurants --file restaurants.json
2026-12-02T15:54:23.688+0100    connected to: mongodb://localhost/
2026-12-02T15:54:23.801+0100    3772 document(s) imported successfully. 0 document(s) failed to import.
root@ServerDesHomes:/home/frit/SCHULE/INSYmongo# mongosh
Current Mongosh Log ID: 6b103124146833d1f4b2acc1
Connecting to:          mongodb://127.0.0.1:27017/?directConnection=true&serverSelectionTimeoutMS=2000&appName=mongosh+2.14.3
Using MongoDB:          9.0.8
Using Mongosh:          2.14.3

test> use restaurantdb
switched to db restaurantdb
restaurantdb>
```

## 3. MongoDB Queries (Aufgaben 1 bis 20)

### Aufgabe 1: Alle Dokumente in der Collection `restaurants` anzeigen
```javascript
db.restaurants.find()
```
```javascript
restaurantdb> db.restaurants.find()
[
  {
    _id: ObjectId('6b10311f76a54a00a694b577'),
    address: {
      building: '8825',
      coord: [ -73.8803827, 40.7643124 ],
      street: 'Astoria Boulevard',
      zipcode: '11369'
    },
    borough: 'Queens',
    cuisine: 'American ',
    grades: [
      { date: ISODate('2014-11-15T00:00:00.000Z'), grade: 'Z', score: 38 },
      { date: ISODate('2014-05-02T00:00:00.000Z'), grade: 'A', score: 10 },
      { date: ISODate('2013-03-02T00:00:00.000Z'), grade: 'A', score: 7 },
      { date: ISODate('2012-02-10T00:00:00.000Z'), grade: 'A', score: 13 }
    ],
    name: 'Brunos On The Boulevard',
    restaurant_id: '40356151'
  },
  // ... weitere Dokumente
]
```

### Aufgabe 2: Felder `restaurant_id`, `name`, `borough` und `cuisine` anzeigen
```javascript
db.restaurants.find({}, { restaurant_id: 1, name: 1, borough: 1, cuisine: 1 })
```
```javascript
restaurantdb> db.restaurants.find({}, { restaurant_id: 1, name: 1, borough: 1, cuisine: 1 })
[
  {
    _id: ObjectId('6b10311f76a54a00a694b577'),
    borough: 'Queens',
    cuisine: 'American ',
    name: 'Brunos On The Boulevard',
    restaurant_id: '40356151'
  },
  {
    _id: ObjectId('6b10311f76a54a00a694b578'),
    borough: 'Queens',
    cuisine: 'Jewish/Kosher',
    name: 'Tov Kosher Kitchen',
    restaurant_id: '40356068'
  }
  // ... weitere Dokumente
]
```

### Aufgabe 3: Felder `restaurant_id`, `name`, `borough` und `cuisine` anzeigen, `_id` ausschließen
```javascript
db.restaurants.find({}, { restaurant_id: 1, name: 1, borough: 1, cuisine: 1, _id: 0 })
```
```javascript
restaurantdb> db.restaurants.find({}, { restaurant_id: 1, name: 1, borough: 1, cuisine: 1, _id: 0 })
[
  {
    borough: 'Queens',
    cuisine: 'American ',
    name: 'Brunos On The Boulevard',
    restaurant_id: '40356151'
  },
  {
    borough: 'Queens',
    cuisine: 'Jewish/Kosher',
    name: 'Tov Kosher Kitchen',
    restaurant_id: '40356068'
  }
  // ... weitere Dokumente
]
```

### Aufgabe 4: Felder `restaurant_id`, `name`, `borough` und `zipcode` anzeigen, `_id` ausschließen
```javascript
db.restaurants.find({}, { restaurant_id: 1, name: 1, borough: 1, "address.zipcode": 1, _id: 0 })
```
```javascript
restaurantdb> db.restaurants.find({}, { restaurant_id: 1, name: 1, borough: 1, "address.zipcode": 1, _id: 0 })
[
  {
    address: { zipcode: '11369' },
    borough: 'Queens',
    name: 'Brunos On The Boulevard',
    restaurant_id: '40356151'
  },
  {
    address: { zipcode: '11374' },
    borough: 'Queens',
    name: 'Tov Kosher Kitchen',
    restaurant_id: '40356068'
  }
  // ... weitere Dokumente
]
```

### Aufgabe 5: Alle Restaurants im Stadtteil `Bronx` anzeigen
```javascript
db.restaurants.find({ borough: "Bronx" })
```
```javascript
restaurantdb> db.restaurants.find({ borough: "Bronx" })
[
  {
    _id: ObjectId('6b10311f76a54a00a694b57d'),
    address: {
      building: '2300',
      coord: [ -73.8786113, 40.8502883 ],
      street: 'Southern Boulevard',
      zipcode: '10460'
    },
    borough: 'Bronx',
    cuisine: 'American ',
    grades: [
      { date: ISODate('2014-05-28T00:00:00.000Z'), grade: 'A', score: 11 },
      { date: ISODate('2013-06-19T00:00:00.000Z'), grade: 'A', score: 4 },
      { date: ISODate('2012-06-15T00:00:00.000Z'), grade: 'A', score: 3 }
    ],
    name: 'Wild Asia',
    restaurant_id: '40357217'
  }
  // ... weitere Dokumente
]
```

### Aufgabe 6: Die ersten 5 Restaurants im Stadtteil `Bronx` anzeigen
```javascript
db.restaurants.find({ borough: "Bronx" }).limit(5)
```
```javascript
restaurantdb> db.restaurants.find({ borough: "Bronx" }).limit(5)
[
  {
    _id: ObjectId('6b10311f76a54a00a694b57d'),
    borough: 'Bronx',
    cuisine: 'American ',
    name: 'Wild Asia',
    restaurant_id: '40357217'
    // ...
  },
  {
    _id: ObjectId('6b10311f76a54a00a694b583'),
    borough: 'Bronx',
    cuisine: 'Bakery',
    name: 'Morris Park Bake Shop',
    restaurant_id: '30075445'
    // ...
  }
  // ... insgesamt 5 Dokumente
]
```

### Aufgabe 7: Die nächsten 5 Restaurants im Stadtteil `Bronx` nach Überspringen der ersten 5
```javascript
db.restaurants.find({ borough: "Bronx" }).skip(5).limit(5)
```
```javascript
restaurantdb> db.restaurants.find({ borough: "Bronx" }).skip(5).limit(5)
[
  {
    _id: ObjectId('6b10311f76a54a00a694b5b3'),
    borough: 'Bronx',
    cuisine: 'Ice Cream, Gelato, Yogurt, Ices',
    name: 'Carvel Ice Cream',
    restaurant_id: '40363093'
    // ...
  },
  {
    _id: ObjectId('6b10311f76a54a00a694b5d4'),
    borough: 'Bronx',
    cuisine: 'American ',
    name: 'The New Starling Athletic Club Of The Bronx',
    restaurant_id: '40364956'
    // ...
  }
  // ... insgesamt 5 Dokumente
]
```

### Aufgabe 8: Restaurants mit einem Score von mehr als 90
```javascript
db.restaurants.find({ grades: { $elemMatch: { score: { $gt: 90 } } } })
```
```javascript
restaurantdb> db.restaurants.find({ grades: { $elemMatch: { score: { $gt: 90 } } } })
[
  {
    _id: ObjectId('6b10311f76a54a00a694b6d2'),
    borough: 'Manhattan',
    cuisine: 'American ',
    grades: [
      { date: ISODate('2014-08-22T00:00:00.000Z'), grade: 'A', score: 11 },
      { date: ISODate('2014-03-28T00:00:00.000Z'), grade: 'C', score: 131 },
      // ...
    ],
    name: "Murals On 54/Randolphs'S",
    restaurant_id: '40372466'
  },
  {
    _id: ObjectId('6b10311f76a54a00a694b76f'),
    borough: 'Manhattan',
    cuisine: 'Indian',
    name: 'Gandhi',
    restaurant_id: '40381295'
    // score: 92
  },
  {
    _id: ObjectId('6b10311f76a54a00a694b8da'),
    borough: 'Manhattan',
    cuisine: 'Pizza/Italian',
    name: 'Bella Napoli',
    restaurant_id: '40393488'
    // score: 98
  }
]
```

### Aufgabe 9: Restaurants mit einem Score > 80 und < 100
```javascript
db.restaurants.find({ grades: { $elemMatch: { score: { $gt: 80, $lt: 100 } } } })
```
```javascript
restaurantdb> db.restaurants.find({ grades: { $elemMatch: { score: { $gt: 80, $lt: 100 } } } })
[
  {
    _id: ObjectId('6b10311f76a54a00a694b76f'),
    borough: 'Manhattan',
    cuisine: 'Indian',
    name: 'Gandhi',
    restaurant_id: '40381295'
    // score: 92
  },
  {
    _id: ObjectId('6b10311f76a54a00a694b8da'),
    borough: 'Manhattan',
    cuisine: 'Pizza/Italian',
    name: 'Bella Napoli',
    restaurant_id: '40393488'
    // score: 98
  },
  {
    _id: ObjectId('6b10311f76a54a00a694c144'),
    borough: 'Manhattan',
    cuisine: 'American ',
    name: 'West 79Th Street Boat Basin Cafe',
    restaurant_id: '40756344'
    // score: 89
  }
]
```

### Aufgabe 10: Restaurants mit Latitude-Wert kleiner als `-95.754168`
```javascript
db.restaurants.find({ "address.coord.0": { $lt: -95.754168 } })
```
```javascript
restaurantdb> db.restaurants.find({ "address.coord.0": { $lt: -95.754168 } })
[
  {
    _id: ObjectId('6b10311f76a54a00a694bbc4'),
    address: { coord: [ -101.8945214, 33.5197474 ], /* ... */ },
    borough: 'Queens',
    cuisine: 'American ',
    name: 'Burger King',
    restaurant_id: '40534067'
  },
  {
    _id: ObjectId('6b10311f76a54a00a694bf2a'),
    address: { coord: [ -119.6368672, 36.2504996 ], /* ... */ },
    borough: 'Queens',
    cuisine: 'Italian',
    name: "Cascarino'S",
    restaurant_id: '40668681'
  },
  {
    _id: ObjectId('6b10311f76a54a00a694c3cf'),
    address: { coord: [ -111.9975205, 42.0970258 ], /* ... */ },
    borough: 'Manhattan',
    cuisine: 'Japanese',
    name: 'Sports Center At Chelsea Piers (Sushi Bar)',
    restaurant_id: '40882356'
  }
]
```

### Aufgabe 11: Keine `'American'`-Küche, Score > 70 und Latitude < `-65.754168`
```javascript
db.restaurants.find({
  $and: [
    { cuisine: { $ne: "American " } },
    { "grades.score": { $gt: 70 } },
    { "address.coord.0": { $lt: -65.754168 } }
  ]
})
```
```javascript
restaurantdb> db.restaurants.find({
  $and: [
    { cuisine: { $ne: "American " } },
    { "grades.score": { $gt: 70 } },
    { "address.coord.0": { $lt: -65.754168 } }
  ]
})
[
  {
    _id: ObjectId('6b10311f76a54a00a694b76f'),
    borough: 'Manhattan',
    cuisine: 'Indian',
    name: 'Gandhi',
    restaurant_id: '40381295'
  },
  {
    _id: ObjectId('6b10311f76a54a00a694b8da'),
    borough: 'Manhattan',
    cuisine: 'Pizza/Italian',
    name: 'Bella Napoli',
    restaurant_id: '40393488'
  },
  {
    _id: ObjectId('6b10311f76a54a00a694b8e5'),
    borough: 'Bronx',
    cuisine: 'Latin (Cuban, Dominican, Puerto Rican, South & Central American)',
    name: 'El Molino Rojo Restaurant',
    restaurant_id: '40393688'
  },
  {
    _id: ObjectId('6b10311f76a54a00a694ba31'),
    borough: 'Brooklyn',
    cuisine: 'Bakery',
    name: 'Fortunato Bros Cafe & Bakery',
    restaurant_id: '40400561'
  },
  {
    _id: ObjectId('6b10311f76a54a00a694c05e'),
    borough: 'Manhattan',
    cuisine: 'Italian',
    name: 'Two Boots Grand Central',
    restaurant_id: '40725591'
  }
]
```

### Aufgabe 12: Keine `'American'`-Küche, Score > 70, Longitude < `-65.754168` (ohne `$and`)
```javascript
db.restaurants.find({
  cuisine: { $ne: "American " },
  "grades.score": { $gt: 70 },
  "address.coord.0": { $lt: -65.754168 }
})
```
```javascript
restaurantdb> db.restaurants.find({
  cuisine: { $ne: "American " },
  "grades.score": { $gt: 70 },
  "address.coord.0": { $lt: -65.754168 }
})
[
  // Identisches Ergebnis (5 Dokumente: Gandhi, Bella Napoli, El Molino Rojo Restaurant, Fortunato Bros Cafe & Bakery, Two Boots Grand Central)
]
```

### Aufgabe 13: Keine `'American'`-Küche, Grade `'A'`, nicht in `Brooklyn`, sortiert nach `cuisine` absteigend
```javascript
db.restaurants.find({
  cuisine: { $ne: "American " },
  "grades.grade": "A",
  borough: { $ne: "Brooklyn" }
}).sort({ cuisine: -1 })
```
```javascript
restaurantdb> db.restaurants.find({
  cuisine: { $ne: "American " },
  "grades.grade": "A",
  borough: { $ne: "Brooklyn" }
}).sort({ cuisine: -1 })
[
  {
    _id: ObjectId('6b10311f76a54a00a694bd3b'),
    borough: 'Queens',
    cuisine: 'Vietnamese/Cambodian/Malaysia',
    name: 'Pho Bac Vietnamese Seafood Cuisine',
    restaurant_id: '40578058'
  },
  {
    _id: ObjectId('6b10311f76a54a00a694c121'),
    borough: 'Manhattan',
    cuisine: 'Vietnamese/Cambodian/Malaysia',
    name: 'Nha-Trang Centre Vietnam Restaurant',
    restaurant_id: '40751226'
  }
  // ... weitere Dokumente
]
```

### Aufgabe 14: Name beginnt mit `'Wil'`
```javascript
db.restaurants.find(
  { name: /^Wil/ },
  { restaurant_id: 1, name: 1, borough: 1, cuisine: 1, _id: 0 }
)
```
```javascript
restaurantdb> db.restaurants.find(
  { name: /^Wil/ },
  { restaurant_id: 1, name: 1, borough: 1, cuisine: 1, _id: 0 }
)
[
  {
    borough: 'Brooklyn',
    cuisine: 'Delicatessen',
    name: "Wilken'S Fine Food",
    restaurant_id: '40356483'
  },
  {
    borough: 'Bronx',
    cuisine: 'American ',
    name: 'Wild Asia',
    restaurant_id: '40357217'
  },
  {
    borough: 'Bronx',
    cuisine: 'Pizza',
    name: 'Wilbel Pizza',
    restaurant_id: '40871979'
  }
]
```

### Aufgabe 15: Name endet mit `'ces'`
```javascript
db.restaurants.find(
  { name: /ces$/ },
  { restaurant_id: 1, name: 1, borough: 1, cuisine: 1, _id: 0 }
)
```
```javascript
restaurantdb> db.restaurants.find(
  { name: /ces$/ },
  { restaurant_id: 1, name: 1, borough: 1, cuisine: 1, _id: 0 }
)
[
  {
    borough: 'Manhattan',
    cuisine: 'American ',
    name: 'Pieces',
    restaurant_id: '40399910'
  },
  {
    borough: 'Queens',
    cuisine: 'American ',
    name: 'S.M.R Restaurant Services',
    restaurant_id: '40403857'
  },
  {
    borough: 'Manhattan',
    cuisine: 'American ',
    name: 'Good Shepherd Services',
    restaurant_id: '40403989'
  },
  {
    borough: 'Queens',
    cuisine: 'Ice Cream, Gelato, Yogurt, Ices',
    name: "The Ice Box-Ralph'S Famous Italian Ices",
    restaurant_id: '40690899'
  },
  {
    borough: 'Brooklyn',
    cuisine: 'Jewish/Kosher',
    name: 'Alices',
    restaurant_id: '40782042'
  },
  {
    borough: 'Manhattan',
    cuisine: 'American ',
    name: 'Re: Sources',
    restaurant_id: '40876068'
  }
]
```

### Aufgabe 16: Name enthält `'Reg'`
```javascript
db.restaurants.find(
  { name: /Reg/ },
  { restaurant_id: 1, name: 1, borough: 1, cuisine: 1, _id: 0 }
)
```
```javascript
restaurantdb> db.restaurants.find(
  { name: /Reg/ },
  { restaurant_id: 1, name: 1, borough: 1, cuisine: 1, _id: 0 }
)
[
  {
    borough: 'Brooklyn',
    cuisine: 'American ',
    name: 'Regina Caterers',
    restaurant_id: '40356649'
  },
  {
    borough: 'Manhattan',
    cuisine: 'Café/Coffee/Tea',
    name: 'Caffe Reggio',
    restaurant_id: '40369418'
  },
  {
    borough: 'Manhattan',
    cuisine: 'American ',
    name: 'Regency Hotel',
    restaurant_id: '40382679'
  },
  {
    borough: 'Manhattan',
    cuisine: 'American ',
    name: 'Regency Whist Club',
    restaurant_id: '40402377'
  },
  {
    borough: 'Queens',
    cuisine: 'American ',
    name: 'Rego Park Cafe',
    restaurant_id: '40523342'
  },
  {
    borough: 'Queens',
    cuisine: 'Pizza',
    name: 'Regina Pizza',
    restaurant_id: '40801325'
  },
  {
    borough: 'Manhattan',
    cuisine: 'American ',
    name: 'Regal Entertainment Group',
    restaurant_id: '40891782'
  }
]
```

### Aufgabe 17: Restaurants in `Bronx` mit `American` oder `Chinese` Küche
```javascript
db.restaurants.find({
  borough: "Bronx",
  $or: [
    { cuisine: "American " },
    { cuisine: "Chinese" }
  ]
})
```
```javascript
restaurantdb> db.restaurants.find({
  borough: "Bronx",
  $or: [
    { cuisine: "American " },
    { cuisine: "Chinese" }
  ]
})
[
  {
    _id: ObjectId('6b10311f76a54a00a694b57d'),
    borough: 'Bronx',
    cuisine: 'American ',
    name: 'Wild Asia',
    restaurant_id: '40357217'
    // ...
  },
  {
    _id: ObjectId('6b10311f76a54a00a694b596'),
    borough: 'Bronx',
    cuisine: 'Chinese',
    name: 'Happy Garden',
    restaurant_id: '40363289'
    // ...
  }
  // ... weitere Dokumente
]
```

### Aufgabe 18: Restaurants in `Staten Island`, `Queens`, `Bronx` oder `Brooklyn`
```javascript
db.restaurants.find(
  { borough: { $in: ["Staten Island", "Queens", "Bronx", "Brooklyn"] } },
  { restaurant_id: 1, name: 1, borough: 1, cuisine: 1, _id: 0 }
)
```
```javascript
restaurantdb> db.restaurants.find(
  { borough: { $in: ["Staten Island", "Queens", "Bronx", "Brooklyn"] } },
  { restaurant_id: 1, name: 1, borough: 1, cuisine: 1, _id: 0 }
)
[
  {
    borough: 'Queens',
    cuisine: 'American ',
    name: 'Brunos On The Boulevard',
    restaurant_id: '40356151'
  },
  {
    borough: 'Queens',
    cuisine: 'Jewish/Kosher',
    name: 'Tov Kosher Kitchen',
    restaurant_id: '40356068'
  }
  // ... weitere Dokumente
]
```

### Aufgabe 19: Restaurants NICHT in `Staten Island`, `Queens`, `Bronx` oder `Brooklyn`
```javascript
db.restaurants.find(
  { borough: { $nin: ["Staten Island", "Queens", "Bronx", "Brooklyn"] } },
  { restaurant_id: 1, name: 1, borough: 1, cuisine: 1, _id: 0 }
)
```
```javascript
restaurantdb> db.restaurants.find(
  { borough: { $nin: ["Staten Island", "Queens", "Bronx", "Brooklyn"] } },
  { restaurant_id: 1, name: 1, borough: 1, cuisine: 1, _id: 0 }
)
[
  {
    borough: 'Manhattan',
    cuisine: 'Irish',
    name: 'Dj Reynolds Pub And Restaurant',
    restaurant_id: '30191841'
  },
  {
    borough: 'Manhattan',
    cuisine: 'American ',
    name: 'Glorious Food',
    restaurant_id: '40361521'
  }
  // ... weitere Dokumente
]
```

### Aufgabe 20: Restaurants mit einem Score von nicht mehr als 10 ($\le 10$)
```javascript
db.restaurants.find(
  { "grades.score": { $not: { $gt: 10 } } },
  { restaurant_id: 1, name: 1, borough: 1, cuisine: 1, _id: 0 }
)
```
```javascript
restaurantdb> db.restaurants.find(
  { "grades.score": { $not: { $gt: 10 } } },
  { restaurant_id: 1, name: 1, borough: 1, cuisine: 1, _id: 0 }
)
[
  {
    borough: 'Brooklyn',
    cuisine: 'American ',
    name: 'C & C Catering Service',
    restaurant_id: '40357437'
  },
  {
    borough: 'Manhattan',
    cuisine: 'American ',
    name: '1 East 66Th Street Kitchen',
    restaurant_id: '40359480'
  }
  // ... weitere Dokumente
]
```

## 4. Abschluss und Dateiablage auf dem Server
```bash
exit
mkdir task1
mv restaurants.json task1/restaurants.json
mv restaurants.zip task1/restaurants.zip
```
```bash
restaurantdb> exit
root@ServerDesHomes:/home/frit/SCHULE/INSYmongo# mkdir task1
root@ServerDesHomes:/home/frit/SCHULE/INSYmongo# mv restaurants.json task1/restaurants.json
root@ServerDesHomes:/home/frit/SCHULE/INSYmongo# mv restaurants.zip task1/restaurants.zip
root@ServerDesHomes:/home/frit/SCHULE/INSYmongo#
```