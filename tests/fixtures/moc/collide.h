#pragma once
#include <QObject>
namespace a {
class View : public QObject
{
    Q_OBJECT
signals:
    void aSig();
};
}
namespace b {
class View : public QObject
{
    Q_OBJECT
signals:
    void bSig();
};
}
