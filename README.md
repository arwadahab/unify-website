# Unify

**Campus Life, Unified.**

Unify is a student planner website that brings everything a university student needs to stay organized into one place: lecture schedule, quiz and assignment deadlines, to-do list, GPA calculator, subject notes, and reminders.

Built as a university project for the **Information Systems** course.

---

## Table of Contents

- [About](#about)
- [Features](#features)
- [Tech Stack](#tech-stack)
- [System Architecture](#system-architecture)
- [Project Structure](#project-structure)
- [Getting Started](#getting-started)
- [Usage](#usage)
- [Screenshots](#screenshots)
- [Roadmap](#roadmap)
- [Team](#team)
- [License](#license)

---

## About

Students often juggle lecture times, quiz dates, assignment deadlines, personal tasks, and grades across many different apps, chats, and notebooks. Unify combines all of this into a single website so students can plan their academic life, track their progress, and never miss a deadline.

## Features

- **Lecture Schedule**: view and manage weekly lectures
- **Quizzes and Assignments**: track due dates in one place
- **To-Do List**: create, complete, and organize personal tasks
- **GPA Calculator**: calculate semester and cumulative GPA
- **Notes per Subject**: keep organized notes for each course
- **Notifications**: reminders for upcoming deadlines and lectures

## Tech Stack

| Layer | Technology |
|-------|------------|
| Frontend | _Add your frontend stack (e.g., HTML/CSS/JavaScript, React, Flutter Web)_ |
| Backend | Firebase |
| Database | _Add your database (e.g., Cloud Firestore)_ |
| Authentication | _Add if used (e.g., Firebase Authentication)_ |
| Hosting | _Add if used (e.g., Firebase Hosting)_ |
| Version Control | Git and GitHub |

## System Architecture

```
┌──────────────┐        ┌──────────────────┐        ┌──────────────┐
│   Student    │ ─────► │  Unify Website   │ ─────► │   Firebase   │
│  (Browser)   │ ◄───── │    (Front-end)    │ ◄───── │  (Back-end)   │
└──────────────┘        └──────────────────┘        └──────────────┘
```

The website handles the user interface and logic, while Firebase stores user data (schedules, tasks, notes, grades) and handles notifications.

## Project Structure

```
unify/
├── public/             # Static assets (logo, images)
├── src/                # Source code
│   ├── components/     # UI components
│   ├── pages/          # Website pages
│   └── services/       # Firebase and data logic
├── docs/               # Proposal and documentation
└── README.md
```

> Update this to match your actual folder layout.

## Getting Started

### Prerequisites

- A modern web browser
- Git
- A Firebase project (for back-end setup)
- _Add any other tools you use (e.g., Node.js)_

### Installation

1. Clone the repository:

   ```bash
   git clone https://github.com/your-username/unify.git
   cd unify
   ```

2. Install dependencies (if applicable):

   ```bash
   npm install
   ```

3. Add your Firebase configuration:

   Create your Firebase config file and add your project keys. **Never commit your private keys to GitHub.**

4. Run the project:

   ```bash
   npm start
   ```

## Usage

1. Create an account or log in.
2. Add your lectures to the schedule.
3. Add quizzes and assignment deadlines.
4. Manage your daily tasks in the to-do list.
5. Add subjects and keep notes for each one.
6. Use the GPA calculator to track your grades.
7. Turn on notifications to get deadline reminders.

## Screenshots

<!-- Add screenshots to a /screenshots folder and link them here -->
![Home Page](screenshots/home.png)

## Roadmap

- [x] Project proposal
- [x] Design (logo, colors, wireframes)
- [ ] Authentication
- [ ] Lecture schedule
- [ ] Deadlines tracker
- [ ] To-do list
- [ ] GPA calculator
- [ ] Notes per subject
- [ ] Notifications
- [ ] Testing and final presentation

## Team

| Arwa Mohamed Dahab : 4250201 |
| Yousssef Tamer Melegy : 4250546 |
| Mohamed Obaid Mohamed : 4250524 |
| Habiba Mohamed Mohamed :4250552 |

**Instructor:** Dr. Khaled Morsey

## License

This project was created for educational purposes as part of a university course.
