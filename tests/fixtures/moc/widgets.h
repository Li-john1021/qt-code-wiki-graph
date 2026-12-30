#pragma once
#include <QObject>
namespace md {
class MainWindow : public QObject
{
    Q_OBJECT
signals:
    void aVeryLongSignalNameThatExceedsThirtyOneCharacters(int value);
    void shortSig();
public slots:
    void handleSomething();
};
}
class Plain : public QObject
{
    Q_OBJECT
signals:
    void plainSig();
};
